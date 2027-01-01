// "Resetear tiempo" buttons of the VyMC admin: POST /api/vymc/<semana>/tiempo/ with tiempo = null, then reload.
// The API accepts the admin session; Django's CSRF token goes in the X-CSRFToken header.
document.addEventListener('click', async (event) => {
  const btn = event.target.closest('.vymc-reset-tiempo');
  if (!btn) return;
  event.preventDefault();

  if (!window.confirm('¿Resetear el tiempo de esta parte?\n\nSe recargará la página y los cambios sin guardar se perderán.')) return;

  const token = document.querySelector('input[name=csrfmiddlewaretoken]');
  const label = btn.textContent;
  btn.disabled = true;
  btn.textContent = 'Reseteando…';
  try {
    const res = await fetch(`/api/vymc/${btn.dataset.semana}/tiempo/`, {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json', 'X-CSRFToken': token ? token.value : '' },
      body: JSON.stringify({ numero: Number(btn.dataset.numero), tiempo: null }),
    });
    if (!res.ok) throw new Error(String(res.status));
    window.location.reload();
  } catch (e) {
    btn.disabled = false;
    btn.textContent = label;
    window.alert('No se pudo resetear el tiempo (' + e.message + '). Inténtalo de nuevo.');
  }
});
