// Small helpers. Every page also works without this file.
const connect = document.getElementById('connect');
if (connect) {
  const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
  if (zone) connect.href += '?tz=' + encodeURIComponent(zone);
  connect.addEventListener('click', () => { connect.textContent = 'Opening…'; });
}
for (const select of document.querySelectorAll('.filters select')) {
  select.addEventListener('change', () => select.form.requestSubmit());
}
