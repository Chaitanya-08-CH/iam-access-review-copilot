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
