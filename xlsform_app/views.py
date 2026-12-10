import logging
import os
import re
import shutil
import tempfile
import zipfile

from defusedxml import ElementTree as SafeElementTree
from defusedxml.common import DefusedXmlException
from django import forms
from django.conf import settings
from django.http import Http404, HttpResponse
from django.shortcuts import render

import pyxform
from pyxform import xls2json
from pyxform.errors import PyXFormError
from pyxform.utils import has_external_choices
from pyxform.validators import odk_validate
from pyxform.validators.odk_validate import ODKValidateError
from pyxform.xls2json_backends import sheet_to_csv

from . import storage

logger = logging.getLogger(__name__)

# Sent with converted files served by this app. They hold whatever the uploader
# put in them, so a browser must never render one as a page of this site.
DOWNLOAD_CSP = "sandbox; default-src 'none'"


class RejectedUpload(Exception):
    """The upload was refused before conversion; the message is shown to the user."""


def too_large_message():
    megabytes = settings.MAX_UPLOAD_SIZE / (1024 * 1024)
    return f'The file is too large. The limit is {megabytes:g} MB.'


class UploadFileForm(forms.Form):
    file = forms.FileField()

    def clean_file(self):
        file = self.cleaned_data['file']
        if file.size > settings.MAX_UPLOAD_SIZE:
            raise forms.ValidationError(too_large_message())
        return file


def clean_name(name):
    # name will be used in a URL and # and , aren't valid characters
    return re.sub("#|,", "", name)


def append_cors_headers(request, response):
    request_origin = request.META.get('HTTP_ORIGIN')
    if request_origin and request_origin in settings.CORS_ALLOWED_ORIGINS:
        response["Access-Control-Allow-Origin"] = request_origin
        response["Access-Control-Allow-Methods"] = "GET"


def handle_uploaded_file(file, directory):
    filepath = os.path.join(directory, clean_name(file.name))
    with open(filepath, 'wb') as destination:
        for chunk in file.chunks():
            destination.write(chunk)
    return filepath


def reject_dtd(xml_path):
    """Refuse an XForm that has a DOCTYPE declaration.

    No XForm needs one, and leaving DTD processing out is the usual precaution
    when handling XML from strangers.
    """
    try:
        SafeElementTree.parse(xml_path, forbid_dtd=True)
    except DefusedXmlException:
        raise RejectedUpload('XForms with a DOCTYPE declaration are not accepted.')
    except SafeElementTree.ParseError as e:
        raise RejectedUpload(f'The file is not well-formed XML: {e}')


def reject_oversized_workbook(path):
    """Refuse an .xlsx whose contents expand beyond MAX_UNCOMPRESSED_SIZE.

    An .xlsx is a zip file, so a small upload can hold a very large sheet.
    Reading stops at each member's declared size, so the sizes can be trusted.
    """
    try:
        with zipfile.ZipFile(path) as workbook:
            total = sum(member.file_size for member in workbook.infolist())
    except (zipfile.BadZipFile, OSError):
        return  # Not a zip file; pyxform reports what is wrong with it.
    if total > settings.MAX_UNCOMPRESSED_SIZE:
        raise RejectedUpload('The workbook is too large to convert.')


def convert(upload_path, filename, ext, out_dir):
    """Convert an XLSForm, or validate an XForm, writing results to out_dir.

    Returns (error, warnings, outputs), where outputs maps 'xform' and
    optionally 'itemsets' to file paths.
    """
    warnings = []
    outputs = {}
    try:
        if ext.lower() == '.xml':
            reject_dtd(upload_path)
            xml_path = shutil.copy(upload_path, out_dir)
            warnings = odk_validate.check_xform(xml_path)
        else:
            reject_oversized_workbook(upload_path)
            xml_path = os.path.join(out_dir, filename + '.xml')
            json_survey = xls2json.parse_file_to_json(upload_path, warnings=warnings)
            survey = pyxform.create_survey_element_from_dict(json_survey)
            # Also runs ODK Validate on the result.
            survey.print_xform_to_file(xml_path, warnings=warnings, pretty_print=False)

            if has_external_choices(json_survey):
                # Create a csv for the external choices
                itemsets_csv = os.path.join(out_dir, "itemsets.csv")
                if sheet_to_csv(upload_path, itemsets_csv, "external_choices"):
                    outputs['itemsets'] = itemsets_csv
                else:
                    warnings.append("Could not export itemsets.csv, "
                                    "perhaps the external choices sheet is missing.")
        outputs['xform'] = xml_path
    except (PyXFormError, ODKValidateError, RejectedUpload) as e:
        # These describe a problem with the form, which is what the user came for.
        return 'Error: ' + str(e), warnings, {}
    except Exception:
        # Anything else is a problem with the file or this server. Its text can
        # hold server details, so log it and keep it out of the page.
        logger.exception('Conversion failed')
        return ('Error: The file could not be converted. Check that it is a valid '
                'XLSForm (.xlsx, .xls) or XForm (.xml).'), warnings, {}
    return None, warnings, outputs


def hide_paths(text, *directories):
    """Remove this server's scratch directory names from a message."""
    for directory in directories:
        text = text.replace(directory + os.sep, '')
    return text


def convert_and_publish(request, file):
    filename, ext = os.path.splitext(file.name)
    filename = clean_name(filename)

    # The upload itself is only needed during conversion; it is never kept.
    with tempfile.TemporaryDirectory() as work_dir:
        out_dir = os.path.join(work_dir, 'out')
        os.mkdir(out_dir)
        upload_path = handle_uploaded_file(file, work_dir)
        error, warnings, outputs = convert(upload_path, filename, ext, out_dir)

        # ODK Validate names the file it checked, by its full path.
        if error:
            error = hide_paths(error, out_dir, work_dir)
        warnings = [hide_paths(warning, out_dir, work_dir) for warning in warnings]

        urls = {}
        if outputs:
            try:
                published = storage.publish(request, outputs.values())
            except Exception:
                logger.exception('Could not store the converted form')
                error = ('Error: The form was converted, but could not be stored '
                         'for download. Please try again later.')
            else:
                urls = {kind: published[os.path.basename(path)] for kind, path in outputs.items()}

    return {
        'xform_url': urls.get('xform'),
        'itemsets_url': urls.get('itemsets'),
        'error': error,
        'warnings': warnings,
    }


def index(request):
    if request.method == 'POST':  # If the form has been submitted...
        form = UploadFileForm(request.POST, request.FILES)  # A form bound to the POST data
        if form.is_valid():  # All validation rules pass

            conversion_result = convert_and_publish(request, request.FILES['file'])

            return render(request, 'upload.html', {
                'form': UploadFileForm(),
                'xml_path': conversion_result.get('xform_url'),
                'xml_url': conversion_result.get('xform_url'),
                'itemsets_url': conversion_result.get('itemsets_url'),
                'success': not conversion_result.get('error'),
                'error': conversion_result.get('error'),
                'warnings': conversion_result.get('warnings'),
                'result': True,
            })
    else:
        form = UploadFileForm()  # An unbound form

    return render(request, 'upload.html', context={
        'form': form,
    })


def serve_file(request, path):
    """Serve converted files from local storage (unused with S3)."""
    if not settings.TMP_HOME:
        raise Http404()
    path_segments = path.strip("/").split("/")
    if len(path_segments) != 2 or any(segment in (".", "..", "") for segment in path_segments):
        raise Http404()
    file_path = os.path.join(settings.TMP_HOME, *path_segments)
    if not os.path.isfile(file_path):
        raise Http404()

    name = path_segments[1]
    with open(file_path, 'rb') as fo:
        response = HttpResponse(fo.read(), content_type=storage.content_type(name))
    response['Content-Disposition'] = storage.content_disposition(name)
    response['Content-Security-Policy'] = DOWNLOAD_CSP
    append_cors_headers(request, response)
    return response
