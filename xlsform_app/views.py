import os
import re
import shutil
import tempfile

from django import forms
from django.conf import settings
from django.http import Http404, HttpResponse
from django.shortcuts import render

import pyxform
from pyxform import xls2json
from pyxform.utils import has_external_choices
from pyxform.validators import odk_validate
from pyxform.xls2json_backends import sheet_to_csv

from . import storage


class UploadFileForm(forms.Form):
    file = forms.FileField()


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


def convert(upload_path, filename, ext, out_dir):
    """Convert an XLSForm, or validate an XForm, writing results to out_dir.

    Returns (error, warnings, outputs), where outputs maps 'xform' and
    optionally 'itemsets' to file paths.
    """
    warnings = []
    outputs = {}
    try:
        if ext == '.xml':
            xml_path = shutil.copy(upload_path, out_dir)
            warnings = odk_validate.check_xform(xml_path)
        else:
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
    except Exception as e:
        return 'Error: ' + str(e), warnings, {}
    return None, warnings, outputs


def convert_and_publish(request, file):
    filename, ext = os.path.splitext(file.name)
    filename = clean_name(filename)

    # The upload itself is only needed during conversion; it is never kept.
    with tempfile.TemporaryDirectory() as work_dir:
        out_dir = os.path.join(work_dir, 'out')
        os.mkdir(out_dir)
        upload_path = handle_uploaded_file(file, work_dir)
        error, warnings, outputs = convert(upload_path, filename, ext, out_dir)

        urls = {}
        if outputs:
            published = storage.publish(request, outputs.values())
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
    append_cors_headers(request, response)
    return response
