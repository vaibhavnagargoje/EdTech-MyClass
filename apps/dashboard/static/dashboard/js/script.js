// Menu on small screens
(() => {
    const button = document.getElementById('menuButton');
    const overlay = document.getElementById('menuOverlay');
    if (!button || !overlay) return;

    const setOpen = (open) => {
        document.body.classList.toggle('app-menu-open', open);
        button.setAttribute('aria-expanded', String(open));
    };
    button.addEventListener('click', () => setOpen(!document.body.classList.contains('app-menu-open')));
    overlay.addEventListener('click', () => setOpen(false));
    document.addEventListener('keydown', (event) => {
        if (event.key === 'Escape') setOpen(false);
    });
})();

// Show or hide the password
document.querySelectorAll('[data-show-password]').forEach((button) => {
    button.addEventListener('click', () => {
        const input = button.parentElement.querySelector('input');
        const show = input.type === 'password';
        input.type = show ? 'text' : 'password';
        button.setAttribute('aria-label', show ? 'Hide password' : 'Show password');
        button.firstElementChild.className = show ? 'fas fa-eye-slash' : 'fas fa-eye';
    });
});

// Stop a form from being sent twice
document.querySelectorAll('form[data-once]').forEach((form) => {
    form.addEventListener('submit', () => {
        const button = form.querySelector('[type=submit]');
        if (button) setTimeout(() => { button.disabled = true; }, 0);
    });
});
// The browser's Back button can show the page with the button still disabled
window.addEventListener('pageshow', () => {
    document.querySelectorAll('form[data-once] [type=submit]').forEach((button) => { button.disabled = false; });
});
