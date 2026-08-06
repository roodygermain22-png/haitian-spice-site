document.addEventListener('DOMContentLoaded', function () {
  // Mobile nav toggle
  var navToggle = document.getElementById('navToggle');
  var mainNav = document.getElementById('mainNav');
  if (navToggle && mainNav) {
    navToggle.addEventListener('click', function () {
      mainNav.classList.toggle('open');
    });
  }

  // Auto-dismiss flash messages
  document.querySelectorAll('.flash').forEach(function (el, i) {
    setTimeout(function () {
      el.style.transition = 'opacity 0.4s ease';
      el.style.opacity = '0';
      setTimeout(function () { el.remove(); }, 400);
    }, 4500 + i * 300);
  });

  // Checkout payment method toggle
  var paymentInputs = document.querySelectorAll('input[name="payment_method"]');
  if (paymentInputs.length) {
    paymentInputs.forEach(function (input) {
      input.addEventListener('change', function () {
        document.querySelectorAll('.payment-panel').forEach(function (panel) {
          panel.hidden = true;
        });
        var target = document.getElementById(input.dataset.target);
        if (target) target.hidden = false;
      });
    });
  }

  // 3D tilt effect on product photos (mouse-follow perspective)
  var prefersReducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  if (!prefersReducedMotion) {
    var tiltTargets = document.querySelectorAll('.product-card-media, .product-detail-media');
    tiltTargets.forEach(function (wrapper) {
      var img = wrapper.querySelector('img');
      if (!img) return;
      var maxTilt = 12;

      wrapper.addEventListener('mousemove', function (e) {
        var rect = wrapper.getBoundingClientRect();
        var x = (e.clientX - rect.left) / rect.width;
        var y = (e.clientY - rect.top) / rect.height;
        var rotateY = (x - 0.5) * maxTilt * 2;
        var rotateX = (0.5 - y) * maxTilt * 2;
        img.style.transform =
          'rotateX(' + rotateX.toFixed(2) + 'deg) rotateY(' + rotateY.toFixed(2) + 'deg) scale3d(1.08, 1.08, 1.08)';
      });

      wrapper.addEventListener('mouseleave', function () {
        img.style.transform = 'rotateX(0deg) rotateY(0deg) scale3d(1, 1, 1)';
      });
    });
  }
});
