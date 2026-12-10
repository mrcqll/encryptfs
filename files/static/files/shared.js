const form = document.getElementById("shared-download");
const status = document.getElementById("share-status");
const denial = document.getElementById("share-denial");

function loadShareLink() {
    const token = window.location.hash.slice(1);
    if (!token) {
        return;
    }
    history.replaceState(null, "", window.location.pathname);
    form.elements.token.value = token;
    form.querySelector("button").disabled = false;
    form.hidden = false;
    status.hidden = false;
    status.textContent = "Download the file shared with you.";
    if (denial) {
        denial.hidden = true;
    }
}

loadShareLink();
window.addEventListener("hashchange", loadShareLink);
