const photoInput = document.getElementById("id_photo");
const crop = document.getElementById("photo-crop");
const canvas = document.getElementById("crop-preview");
const feedback = document.getElementById("crop-feedback");
const zoom = document.getElementById("id_crop_zoom");
const x = document.getElementById("id_crop_x");
const y = document.getElementById("id_crop_y");

let image;

function drawCrop() {
    if (!image) {
        return;
    }
    const side = Math.min(image.width, image.height) * 100 / Number(zoom.value);
    const left = (image.width - side) * Number(x.value) / 100;
    const top = (image.height - side) * Number(y.value) / 100;
    const context = canvas.getContext("2d");
    context.clearRect(0, 0, canvas.width, canvas.height);
    context.drawImage(image, left, top, side, side, 0, 0, canvas.width, canvas.height);
}

photoInput.addEventListener("change", async () => {
    const file = photoInput.files[0];
    image?.close();
    image = undefined;
    crop.hidden = true;
    feedback.textContent = "";
    if (!file || file.size > 2 * 1024 * 1024) {
        return;
    }

    try {
        const decoded = await createImageBitmap(file, {imageOrientation: "from-image"});
        if (photoInput.files[0] !== file) {
            decoded.close();
            return;
        }
        image = decoded;
        drawCrop();
        crop.hidden = false;
    } catch {
        if (photoInput.files[0] === file) {
            feedback.textContent = "Crop preview unavailable. You can still save a centered crop.";
            zoom.value = "100";
            x.value = "50";
            y.value = "50";
        }
    }
});

for (const control of [zoom, x, y]) {
    control.addEventListener("input", drawCrop);
}
