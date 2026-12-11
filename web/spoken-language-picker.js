(() => {
  const recipient = document.getElementById("gate");
  const language = document.getElementById("spoken-language");
  if (!recipient || !language) return;
  const options = [...language.options];
  function update() {
    const allowed = new Set((recipient.selectedOptions[0]?.dataset.languages || "").split(" "));
    const previous = language.value;
    language.replaceChildren(...options.filter(option => allowed.has(option.value)));
    if (allowed.has(previous)) language.value = previous;
    language.form.querySelector('button[value="send"]').disabled = !language.options.length;
  }
  recipient.addEventListener("change", update);
  update();
})();
