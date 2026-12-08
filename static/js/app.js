document.addEventListener("DOMContentLoaded", () => {
  const toggle = document.querySelector(".menu-toggle");
  const sidebar = document.querySelector(".sidebar");
  if (!toggle || !sidebar) return;
  toggle.addEventListener("click", () => {
    const open = sidebar.classList.toggle("open");
    toggle.setAttribute("aria-expanded", String(open));
  });
  document.addEventListener("click", (event) => {
    if (!sidebar.contains(event.target) && !toggle.contains(event.target)) {
      sidebar.classList.remove("open");
      toggle.setAttribute("aria-expanded", "false");
    }
  });

  const typeSelect = document.querySelector("#question-type");
  if (typeSelect) {
    const textOptions = document.querySelector("#text-option-fields");
    const correctOptions = document.querySelector("#correct-fields");
    const rubric = document.querySelector("#rubric-fields");
    const updateQuestionFields = () => {
      const type = typeSelect.value;
      textOptions.hidden = type !== "mcq" && type !== "multiple_select";
      correctOptions.hidden = type === "descriptive";
      rubric.hidden = type !== "descriptive";
    };
    typeSelect.addEventListener("change", updateQuestionFields);
    updateQuestionFields();
  }

  const timer = document.querySelector("#exam-timer");
  const examForm = document.querySelector("#exam-form");
  if (timer && examForm) {
    let seconds = Number(timer.dataset.seconds);
    const render = () => {
      const minutes = Math.floor(seconds / 60);
      const remainder = String(seconds % 60).padStart(2, "0");
      timer.textContent = `${minutes}:${remainder}`;
    };
    const interval = window.setInterval(() => {
      seconds = Math.max(0, seconds - 1);
      render();
      if (seconds === 0) {
        window.clearInterval(interval);
        const submit = examForm.querySelector('button[name="action"][value="submit"]');
        if (submit) submit.click();
      }
    }, 1000);
  }
});

