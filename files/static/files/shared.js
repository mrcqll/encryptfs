const token = window.location.hash.slice(1);
if (token) {
    history.replaceState(null, "", window.location.pathname);
    const form = document.getElementById("shared-download");
    form.elements.token.value = token;
    form.querySelector("button").disabled = false;
    document.getElementById("share-status").textContent = "Download the file shared with you.";
}
