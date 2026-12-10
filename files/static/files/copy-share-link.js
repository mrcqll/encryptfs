const shareLink = document.getElementById("share-link");
const copyButton = document.getElementById("copy-share-link");
const feedback = document.getElementById("copy-share-feedback");

copyButton.hidden = false;
copyButton.addEventListener("click", async () => {
    try {
        await navigator.clipboard.writeText(shareLink.value);
        feedback.textContent = "Link copied.";
    } catch {
        shareLink.focus();
        shareLink.select();
        feedback.textContent = "Link selected. Use your device’s copy command.";
    }
});
