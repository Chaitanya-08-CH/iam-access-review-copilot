// On narrow screens the navigation folds behind a button. Without scripts it stays visible.
const button = document.querySelector("[data-menu-button]");
const menu = document.getElementById("menu");
if (button && menu) {
  button.hidden = false;
  menu.classList.add("is-closed");
  button.addEventListener("click", () => {
    const isClosed = menu.classList.toggle("is-closed");
    button.setAttribute("aria-expanded", String(!isClosed));
  });
}

// Slow forms say what they are doing, and can't be sent twice.
for (const form of document.querySelectorAll("form[data-busy-text]")) {
  const submit = form.querySelector("button");
  const text = submit.textContent;
  form.addEventListener("submit", () => {
    submit.disabled = true;
    submit.textContent = form.dataset.busyText;
  });
  // The browser can bring back the old page, with its disabled button, on "Back".
  window.addEventListener("pageshow", () => {
    submit.disabled = false;
    submit.textContent = text;
  });
}

// Shows how long a text is while someone types it.
for (const counter of document.querySelectorAll("[data-count-for]")) {
  const text = document.getElementById(counter.dataset.countFor);
  const show = () => {
    counter.textContent = `${text.value.trim().length} characters`;
  };
  text.addEventListener("input", show);
  counter.hidden = false;
  show();
}

// Copies a prepared text into a field, after anything that is already there.
for (const copy of document.querySelectorAll("[data-copy-from]")) {
  const source = document.getElementById(copy.dataset.copyFrom);
  const target = document.getElementById(copy.dataset.copyTo);
  copy.hidden = false;
  copy.addEventListener("click", () => {
    target.value = [target.value.trim(), source.textContent].filter(Boolean).join("\n");
    target.dispatchEvent(new Event("input"));
    target.focus();
  });
}
