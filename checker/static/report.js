// The page works without this. It adds the filter, the copy buttons and opening a row from the floor plan.
const said = document.getElementById("said");

for (const button of document.querySelectorAll(".filters button")) {
  button.addEventListener("click", () => {
    for (const other of document.querySelectorAll(".filters button")) other.setAttribute("aria-pressed", other === button);
    show(button.dataset.show);
  });
}

function show(kind) {
  for (const row of document.querySelectorAll(".row")) row.hidden = kind !== "all" && row.dataset.kind !== kind;
  for (const board of document.querySelectorAll(".board")) {
    const rows = [...board.querySelectorAll(".row:not([hidden])")];
    const places = rows.reduce((sum, row) => sum + row.querySelectorAll(".places > li").length, 0);
    board.hidden = !rows.length;
    board.querySelector("h2 span").textContent = places + (places === 1 ? " problem" : " problems");
  }
}

for (const button of document.querySelectorAll(".copy")) {
  button.addEventListener("click", async () => {
    const code = button.parentElement.querySelector("code");
    let copied = true;
    try {
      await navigator.clipboard.writeText(code.textContent);
    } catch {
      getSelection().selectAllChildren(code);
      copied = document.execCommand("copy");
    }
    button.textContent = said.textContent = copied ? "Copied" : "Press Ctrl+C to copy";
    setTimeout(() => { button.textContent = "Copy command"; said.textContent = ""; }, 2000);
  });
}

function openLinked() {
  const row = document.getElementById(decodeURIComponent(location.hash.slice(1)));
  if (!row || !row.matches("details")) return;
  if (row.hidden) document.querySelector('.filters [data-show="all"]').click();
  row.open = true;
  row.scrollIntoView();
  row.querySelector("summary").focus({ preventScroll: true });
}

addEventListener("hashchange", openLinked);
for (const link of document.querySelectorAll('a[href^="#"]')) {
  // Clicking the same link twice does not change the address, so hashchange alone is not enough.
  link.addEventListener("click", () => { if (link.hash === location.hash) openLinked(); });
}
openLinked();

addEventListener("beforeprint", () => { for (const row of document.querySelectorAll(".row")) row.open = true; });
