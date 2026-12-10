// Replace the submit button with a progress bar while the form converts.
document.addEventListener('DOMContentLoaded', function () {
	var form = document.getElementById('myForm');
	if (!form) {
		return;
	}
	form.addEventListener('submit', function () {
		var progress = document.createElement('div');
		progress.className = 'progress progress-striped active';
		var bar = document.createElement('div');
		bar.className = 'bar bar-full';
		progress.appendChild(bar);
		document.getElementById('submitBtn').replaceWith(progress);
	});
});
