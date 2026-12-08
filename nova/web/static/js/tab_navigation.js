/** Simple tab navigation shared by NOVA and ATLAS. */
for (const button of document.querySelectorAll(".tab-button[data-tab]")) {
  button.addEventListener("click", () => {
    const target = button.dataset.tab;
    if (!document.getElementById(target)) return;
    for (const panel of document.querySelectorAll(".tab-panel")) {
      panel.classList.toggle("hidden", panel.id !== target);
    }
    for (const candidate of document.querySelectorAll(".tab-button[data-tab]")) {
      candidate.classList.toggle("active", candidate.dataset.tab === target);
    }
  });
}

// Deep link from ECHO's connection screen into NOVA's existing
// owner-authenticated certificate enrollment management.
const requestedTab = new URLSearchParams(window.location.search).get("tab");
if (requestedTab) {
  const matchingTab = [...document.querySelectorAll(".tab-button[data-tab]")]
      .find((button) => button.dataset.tab === requestedTab);
  if (matchingTab) matchingTab.click();
}
