
document.addEventListener('DOMContentLoaded', function () {

    const passwordToggles = document.querySelectorAll('.password-toggle');

    passwordToggles.forEach(function (button) {

        button.addEventListener('click', function () {

            const input = document.getElementById(button.dataset.target);

            if (!input) return;

            const isPassword = input.type === 'password';

            input.type = isPassword ? 'text' : 'password';

            button.textContent = isPassword ? 'Tutup' : 'Lihat';

            button.setAttribute(
                'aria-label',
                isPassword ? 'Sembunyikan password' : 'Tampilkan password'
            );

            button.setAttribute(
                'aria-pressed',
                String(isPassword)
            );

        });

    });

});
