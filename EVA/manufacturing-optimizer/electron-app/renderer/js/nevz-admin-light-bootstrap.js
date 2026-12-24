/* Ensure light theme early */
(function () {
  try {
    document.documentElement.setAttribute('data-theme', 'light');
  } catch (e) {}
})();
