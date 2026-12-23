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
    if (copy.dataset.copyMarks) document.getElementById(copy.dataset.copyMarks).value = "1";
    target.focus();
  });
}

// Asks for an AI draft. It is only shown. Using and saving it are separate steps.
for (const panel of document.querySelectorAll("[data-draft-from]")) {
  const result = panel.querySelector("div");
  const draft = result.querySelector("p");
  const ask = panel.querySelector(".actions button");
  const status = panel.querySelector("[role=status]");
  panel.hidden = false;
  ask.addEventListener("click", async () => {
    ask.disabled = true;
    status.textContent = "Writing a draft";
    try {
      const token = panel.closest("form").elements.csrf_token.value;
      const response = await fetch(panel.dataset.draftFrom, {
        method: "POST",
        body: new URLSearchParams({ csrf_token: token }),
      });
      // An expired session leads to the sign-in page, which isn't JSON and also ends up below.
      const answer = await response.json();
      if (!answer.draft) throw new Error(answer.error);
      draft.textContent = answer.draft;
      result.hidden = false;
      status.textContent = "Draft ready.";
    } catch {
      status.textContent = "Draft not available. The standard text is still here.";
    }
    ask.disabled = false;
  });
}

// Warns before the server ends an idle session, so that typed text isn't lost.
const timeout = document.querySelector("[data-idle-minutes]");
if (timeout) {
  const minute = 60 * 1000;
  const limit = Number(timeout.dataset.idleMinutes);
  const notice = timeout.querySelector("div");
  const message = notice.querySelector("p");
  const stay = notice.querySelector("button");
  let timers = [];
  const showSignedOut = () => {
    message.textContent = "You were signed out. Copy any text you want to keep, then sign in again.";
    stay.hidden = true;
    notice.hidden = false;
  };
  const start = () => {
    timers.forEach(clearTimeout);
    notice.hidden = true;
    timers = [
      setTimeout(() => {
        message.textContent = "You will be signed out in 5 minutes, because nothing has happened here.";
        notice.hidden = false;
      }, (limit - 5) * minute),
      setTimeout(showSignedOut, limit * minute),
    ];
  };
  stay.addEventListener("click", async () => {
    try {
      // Any page counts as activity. A session that has ended leads to the sign-in page.
      const response = await fetch("/password");
      if (response.redirected) showSignedOut();
      else start();
    } catch {
      message.textContent = "The server can't be reached. Try again.";
    }
  });
  start();
}
