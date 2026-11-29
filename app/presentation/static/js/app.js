/* Progressive enhancement for the AI ticket creation form (loading spinner & double-submit guard). */
document.addEventListener("DOMContentLoaded", () => {
  const form = document.querySelector("form[data-ai-submit-form]");
  if (!form) {
    return;
  }

  form.addEventListener("submit", (event) => {
    if (form.dataset.submitting === "true") {
      event.preventDefault();
      return;
    }

    if (!form.checkValidity()) {
      return;
    }

    form.dataset.submitting = "true";

    const submitButton = form.querySelector("[data-submit-button]");
    const defaultLabel = form.querySelector("[data-label-default]");
    const loadingLabel = form.querySelector("[data-label-loading]");

    if (submitButton) {
      submitButton.disabled = true;
    }
    if (defaultLabel) {
      defaultLabel.classList.add("d-none");
    }
    if (loadingLabel) {
      loadingLabel.classList.remove("d-none");
    }
  });
});
