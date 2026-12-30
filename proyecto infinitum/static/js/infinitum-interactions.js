/* Mobile navigation, lazy player, and limited-access dialog. */
(() => {
  const nav = document.getElementById('main-nav');
  const menu = document.getElementById('nav-menu-toggle');
  const links = document.getElementById('nav-links');
  function closeMenu(returnFocus = false) {
    nav.classList.remove('menu-open');
    menu.setAttribute('aria-expanded', 'false');
    if (returnFocus) menu.focus();
  }
  menu.addEventListener('click', () => {
    const open = nav.classList.toggle('menu-open');
    menu.setAttribute('aria-expanded', String(open));
  });
  links.addEventListener('click', e => {
    if (e.target.closest('a')) closeMenu();
  });
  document.addEventListener('click', e => {
    if (!nav.contains(e.target)) closeMenu();
  });
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape' && nav.classList.contains('menu-open')) closeMenu(true);
  });
  window.matchMedia('(min-width: 901px)').addEventListener('change', () => closeMenu());

  const player = document.getElementById('spotify-player');
  const toggle = document.getElementById('sp-toggle');
  const panel = document.getElementById('sp-panel');
  const iframe = document.getElementById('sp-iframe');
  // Prevent the collapsed player from covering essential actions, even on small screens.
  const actions = Array.from(document.querySelectorAll('.hero-cta a, .coming-cta button, .contact-section a, footer a'));
  let queued = false;
  function checkPlayerPosition() {
    queued = false;
    const box = toggle.getBoundingClientRect();
    const overlaps = actions.some(action => {
      const rect = action.getBoundingClientRect();
      return rect.width && rect.height && rect.right > box.left && rect.left < box.right &&
        rect.bottom > box.top && rect.top < box.bottom;
    });
    player.classList.toggle('sp-near-action', overlaps);
  }
  function queuePositionCheck() {
    if (!queued) {
      queued = true;
      requestAnimationFrame(checkPlayerPosition);
    }
  }
  toggle.addEventListener('click', () => {
    const expanded = !player.classList.toggle('sp-collapsed');
    toggle.setAttribute('aria-expanded', String(expanded));
    toggle.setAttribute('aria-label', expanded ? 'Cerrar reproductor' : 'Abrir reproductor');
    panel.inert = !expanded;
    if (expanded && iframe.src === 'about:blank') iframe.src = iframe.dataset.src;
    queuePositionCheck();
  });
  window.addEventListener('scroll', queuePositionCheck, {passive: true});
  window.addEventListener('resize', queuePositionCheck, {passive: true});
  window.addEventListener('load', queuePositionCheck);
  queuePositionCheck();
})();

(() => {
  const get = id => document.getElementById(id);
  const openBtn = get('open-access-protocol');
  const modal = get('access-modal');
  const hold = get('hold-unlock');
  const form = get('access-form');
  const success = get('access-success');
  const duplicate = get('access-duplicate');
  const error = get('access-error');
  const submit = form.querySelector('button[type="submit"]');
  const inputs = Array.from(form.querySelectorAll('input'));
  const holdLabel = hold.querySelector('.hold-label');
  const closeButton = modal.querySelector('.access-close');
  const duration = 1400;
  let unlocked = false;
  let started = 0;
  let holding = false;
  let frame;
  let pending = false;
  let inertElements = [];

  function setLocked(locked) {
    unlocked = !locked;
    form.hidden = locked;
    hold.hidden = false;
    hold.disabled = !locked;
    inputs.forEach(el => { el.disabled = locked; });
    submit.disabled = locked;
    hold.classList.toggle('unlocked', !locked);
    hold.style.setProperty('--hold-progress', locked ? '0%' : '100%');
    holdLabel.textContent = locked ? 'MANTENER PARA DESBLOQUEAR' : 'ACCESS UNLOCKED';
  }

  function resetHold() {
    holding = false;
    cancelAnimationFrame(frame);
    if (!unlocked) hold.style.setProperty('--hold-progress', '0%');
  }

  function unlock() {
    if (unlocked) return;
    resetHold();
    setLocked(false);
    inputs[0].focus();
  }

  function tick(now) {
    if (!holding || unlocked) return;
    const progress = Math.min((now - started) / duration, 1);
    hold.style.setProperty('--hold-progress', (progress * 100).toFixed(1) + '%');
    if (progress >= 1) unlock();
    else frame = requestAnimationFrame(tick);
  }

  function openModal() {
    form.reset();
    success.hidden = duplicate.hidden = error.hidden = true;
    submit.textContent = 'REQUEST ACCESS';
    get('copy-access-token').textContent = 'Copiar token';
    setLocked(true);
    modal.classList.add('is-open');
    modal.setAttribute('aria-hidden', 'false');
    document.body.classList.add('access-locked');
    inertElements = Array.from(document.body.children).filter(element =>
      element !== modal && !element.inert && !['SCRIPT', 'STYLE'].includes(element.tagName));
    inertElements.forEach(el => { el.inert = true; });
    modal.querySelector('.access-content').scrollTop = 0;
    closeButton.focus();
  }

  function closeModal() {
    // A first-time token is shown only once. Don't discard an in-flight response.
    if (pending) return;
    resetHold();
    setLocked(true);
    modal.classList.remove('is-open');
    inertElements.forEach(el => { el.inert = false; });
    inertElements = [];
    document.body.classList.remove('access-locked');
    openBtn.focus({preventScroll: true});
    modal.setAttribute('aria-hidden', 'true');
    get('access-token').textContent = '—';
  }

  openBtn.addEventListener('click', openModal);
  modal.querySelectorAll('[data-close-access]').forEach(el => el.addEventListener('click', closeModal));
  document.addEventListener('keydown', e => {
    if (!modal.classList.contains('is-open')) return;
    if (e.key === 'Escape') { e.preventDefault(); closeModal(); return; }
    if (e.key !== 'Tab') return;
    const focusable = Array.from(modal.querySelectorAll('button:not([disabled]), input:not([disabled]), a[href]'))
      .filter(el => el.getClientRects().length);
    if (!focusable.length) return;
    const first = focusable[0];
    const last = focusable[focusable.length - 1];
    if (e.shiftKey && (document.activeElement === first || !focusable.includes(document.activeElement))) {
      e.preventDefault(); last.focus();
    } else if (!e.shiftKey && (document.activeElement === last || !focusable.includes(document.activeElement))) {
      e.preventDefault(); first.focus();
    }
  });

  // Pointer users keep the original hold animation; keyboard and assistive
  // technology may activate the native button directly without timed holding.
  hold.addEventListener('pointerdown', e => {
    if (unlocked || e.button !== 0 || !e.isPrimary) return;
    e.preventDefault();
    resetHold();
    holding = true;
    started = performance.now();
    try { hold.setPointerCapture(e.pointerId); } catch (_) {}
    frame = requestAnimationFrame(tick);
  });
  ['pointerup', 'pointercancel', 'lostpointercapture', 'pointerleave'].forEach(event =>
    hold.addEventListener(event, resetHold));
  hold.addEventListener('click', e => { if (e.detail === 0) unlock(); });
  hold.addEventListener('keydown', e => {
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault();
      if (!e.repeat) unlock();
    }
  });
  setLocked(true);

  get('copy-access-token').addEventListener('click', async () => {
    const token = get('access-token');
    const button = get('copy-access-token');
    try {
      await navigator.clipboard.writeText(token.textContent);
      button.textContent = 'Token copiado';
    } catch (_) {
      const selection = window.getSelection();
      const range = document.createRange();
      range.selectNodeContents(token);
      selection.removeAllRanges();
      selection.addRange(range);
      button.textContent = 'Token seleccionado: copialo';
    }
  });

  form.addEventListener('submit', async e => {
    e.preventDefault();
    if (!unlocked || pending || !form.reportValidity()) return;
    error.hidden = true;
    const data = Object.fromEntries(new FormData(form).entries());
    const ref = new URLSearchParams(location.search).get('ref');
    let origin = 'direct';
    try { if (document.referrer) origin = new URL(document.referrer).hostname; } catch (_) {}
    data.ref = (ref || origin).slice(0, 120);
    pending = true;
    submit.disabled = closeButton.disabled = true;
    submit.textContent = 'PROCESSING...';
    modal.querySelector('.access-panel').setAttribute('aria-busy', 'true');
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 30000);
    try {
      const response = await fetch('/waitlist', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(data), cache: 'no-store', signal: controller.signal,
      });
      let payload;
      try { payload = await response.json(); } catch (_) {
        throw new Error('El servidor no pudo completar la solicitud. Contactá al estudio si el problema persiste.');
      }
      if (!response.ok || payload.status !== 'ok') throw new Error(payload.message || 'No se pudo guardar la solicitud.');
      form.hidden = hold.hidden = true;
      if (payload.already_registered) {
        duplicate.hidden = false;
        duplicate.focus();
      } else {
        get('queue-position').textContent = String(payload.position).padStart(3, '0');
        get('access-wave').textContent = payload.wave;
        get('access-state').textContent = payload.state;
        get('access-token').textContent = payload.token;
        const expiry = new Date(payload.expires_at);
        get('access-expiry').textContent = Number.isNaN(expiry.getTime()) ? '' :
          'Vence: ' + expiry.toLocaleString('es-UY', {dateStyle: 'medium', timeStyle: 'short', timeZone: 'America/Montevideo'});
        success.hidden = false;
        success.focus();
      }
    } catch (err) {
      error.textContent = err.name === 'AbortError' ? 'La solicitud demoró demasiado. Contactá al estudio si ya fue registrada.' :
        (err.message || 'Error inesperado. Probá de nuevo.');
      error.hidden = false;
      error.scrollIntoView({block: 'nearest'});
    } finally {
      clearTimeout(timeout);
      pending = false;
      submit.disabled = closeButton.disabled = false;
      submit.textContent = 'REQUEST ACCESS';
      modal.querySelector('.access-panel').removeAttribute('aria-busy');
    }
  });
})();
