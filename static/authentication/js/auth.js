
document.addEventListener('DOMContentLoaded', function () {

    // ==================================================
    // AUTOMATIC SUBDOMAIN
    // ==================================================

    const storeName = document.getElementById('id_name');
    const storeSlug = document.getElementById('id_slug');

    let slugEdited = Boolean(storeSlug && storeSlug.value);

    function generateSlug(value) {
        return value
            .toLowerCase()
            .trim()
            .replace(/[^a-z0-9]+/g, '-')
            .replace(/^-+|-+$/g, '')
            .substring(0, 63)
            .replace(/-+$/g, '');
    }

    if (storeName && storeSlug) {

        storeName.addEventListener('input', function () {
            if (!slugEdited) {
                storeSlug.value = generateSlug(storeName.value);
            }
        });

        storeSlug.addEventListener('input', function () {
            slugEdited = true;
            storeSlug.value = storeSlug.value
                .toLowerCase()
                .replace(/[^a-z0-9-]/g, '')
                .substring(0, 63);
        });

        storeSlug.addEventListener('blur', function () {
            storeSlug.value = generateSlug(storeSlug.value);
        });

    }


    // ==================================================
    // LOGO PREVIEW
    // ==================================================

    const logoInput = document.getElementById('id_logo');
    const logoPreview = document.getElementById('logo-preview');

    let previewUrl = null;

    if (logoInput && logoPreview) {

        logoInput.addEventListener('change', function () {

            if (previewUrl) {
                URL.revokeObjectURL(previewUrl);
                previewUrl = null;
            }

            const file = logoInput.files[0];

            logoPreview.hidden = true;
            logoPreview.removeAttribute('src');

            if (!file) return;

            if (!['image/jpeg', 'image/png', 'image/webp'].includes(file.type)) {
                alert('Gunakan format JPG, PNG, atau WebP.');
                logoInput.value = '';
                return;
            }

            if (file.size > 2 * 1024 * 1024) {
                alert('Ukuran logo maksimal 2 MB.');
                logoInput.value = '';
                return;
            }

            previewUrl = URL.createObjectURL(file);

            logoPreview.src = previewUrl;
            logoPreview.hidden = false;

        });

    }

});


document.addEventListener('DOMContentLoaded', function () {
    const field = document.querySelector('[data-otp-field]');
    if (field) {
        const input = field.querySelector('input');
        const cells = field.querySelector('.otp-cells');
        const digits = Array.from(cells.children);

        function updateCells() {
            const current = Math.min(input.selectionStart, digits.length - 1);
            digits.forEach(function (cell, index) {
                cell.textContent = input.value[index] || '';
                cell.classList.toggle('otp-current', index === current);
            });
        }

        field.classList.add('has-otp-cells');
        cells.hidden = false;
        input.addEventListener('input', function () {
            const clean = input.value.replace(/[^0-9]/g, '').slice(0, digits.length);
            if (input.value !== clean) input.value = clean;
            updateCells();
        });
        input.addEventListener('paste', function (event) {
            const pasted = event.clipboardData.getData('text').replace(/[^0-9]/g, '');
            if (pasted.length !== digits.length) return;

            event.preventDefault();
            input.value = pasted;
            updateCells();
        });
        input.addEventListener('focus', updateCells);
        input.addEventListener('click', updateCells);
        input.addEventListener('keyup', updateCells);
        updateCells();
    }

    const resend = document.querySelector('[data-otp-resend]');
    if (resend) {
        const deadline = Date.now() + Number(resend.dataset.otpResend) * 1000;
        const label = resend.textContent;

        function tick() {
            const remaining = Math.max(0, Math.ceil((deadline - Date.now()) / 1000));
            resend.disabled = remaining > 0;
            if (!remaining) {
                resend.textContent = label;
                return;
            }

            const minutes = String(Math.floor(remaining / 60)).padStart(2, '0');
            const seconds = String(remaining % 60).padStart(2, '0');
            resend.textContent = `Kirim ulang dalam ${minutes}:${seconds}`;
            window.setTimeout(tick, 1000);
        }

        tick();
    }
});


document.addEventListener('DOMContentLoaded', function () {

    document.querySelectorAll('.password-toggle').forEach(function (button) {

        button.addEventListener('click', function () {

            const input = document.getElementById(button.dataset.target);

            if (!input) return;

            const isPassword = input.type === 'password';

            input.type = isPassword ? 'text' : 'password';

            button.textContent = isPassword ? 'Tutup' : 'Lihat';

            button.setAttribute('aria-pressed', String(isPassword));

            button.setAttribute(
                'aria-label',
                isPassword ? 'Sembunyikan password' : 'Tampilkan password'
            );

        });

    });

});
