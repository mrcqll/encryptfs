const photoInput = document.getElementById("id_photo");
const savedSource = document.getElementById("id_saved_source");
const recropButton = document.getElementById("recrop-photo");
const crop = document.getElementById("photo-crop");
const canvas = document.getElementById("crop-preview");
const feedback = document.getElementById("crop-feedback");
const zoom = document.getElementById("id_crop_zoom");
const x = document.getElementById("id_crop_x");
const y = document.getElementById("id_crop_y");
const context = canvas.getContext("2d");

let image;
let loadId = 0;
let drag;

function cropBox() {
    const side = Math.min(canvas.width, canvas.height) * 100 / Number(zoom.value);
    return {
        side,
        left: (canvas.width - side) * Number(x.value) / 100,
        top: (canvas.height - side) * Number(y.value) / 100,
    };
}

function drawCrop() {
    if (!image) {
        return;
    }
    const {left, top, side} = cropBox();
    context.clearRect(0, 0, canvas.width, canvas.height);
    context.drawImage(image, 0, 0, canvas.width, canvas.height);
    context.fillStyle = "rgba(17, 13, 30, .64)";
    context.beginPath();
    context.rect(0, 0, canvas.width, canvas.height);
    context.rect(left, top, side, side);
    context.fill("evenodd");
    context.strokeStyle = "#fff";
    context.lineWidth = 2;
    context.strokeRect(left, top, side, side);
    context.fillStyle = "#fff";
    context.fillRect(left + side - 13, top + side - 13, 12, 12);
}

function resetCrop() {
    image?.close?.();
    image = undefined;
    drag = undefined;
    crop.hidden = true;
    savedSource.value = "";
    feedback.textContent = "";
    x.value = "50";
    y.value = "50";
    zoom.value = "100";
    return ++loadId;
}

function showImage(decoded) {
    image = decoded;
    const scale = Math.min(500 / image.width, 380 / image.height);
    canvas.width = Math.max(1, Math.round(image.width * scale));
    canvas.height = Math.max(1, Math.round(image.height * scale));
    drawCrop();
    crop.hidden = false;
}

photoInput.addEventListener("change", async () => {
    const current = resetCrop();
    const file = photoInput.files[0];
    if (!file || file.size > 2 * 1024 * 1024) {
        return;
    }
    try {
        const decoded = await createImageBitmap(file, {imageOrientation: "from-image"});
        if (current !== loadId) {
            decoded.close();
            return;
        }
        showImage(decoded);
    } catch {
        if (current === loadId) {
            feedback.textContent = "Crop preview unavailable. You can still save a centered crop.";
        }
    }
});

if (recropButton) {
    recropButton.hidden = false;
    recropButton.addEventListener("click", async () => {
        const current = resetCrop();
        photoInput.value = "";
        const saved = new Image();
        saved.src = recropButton.dataset.source;
        try {
            await saved.decode();
            if (current !== loadId) {
                return;
            }
            x.value = recropButton.dataset.x || "50";
            y.value = recropButton.dataset.y || "50";
            zoom.value = recropButton.dataset.zoom || "100";
            savedSource.value = recropButton.dataset.revision;
            showImage(saved);
        } catch {
            if (current === loadId) {
                feedback.textContent = "Could not open the saved photo. Reload the page or choose a new photo.";
            }
        }
    });
}

function pointerPosition(event) {
    const bounds = canvas.getBoundingClientRect();
    return {
        x: (event.clientX - bounds.left) * canvas.width / bounds.width,
        y: (event.clientY - bounds.top) * canvas.height / bounds.height,
    };
}

function positionBox(left, top, side) {
    const width = canvas.width - side;
    const height = canvas.height - side;
    x.value = width ? Math.round(Math.max(0, Math.min(left / width, 1)) * 100) : 50;
    y.value = height ? Math.round(Math.max(0, Math.min(top / height, 1)) * 100) : 50;
}

canvas.addEventListener("pointerdown", (event) => {
    if (!image || !event.isPrimary || event.button !== 0) {
        return;
    }
    const point = pointerPosition(event);
    let box = cropBox();
    const dx = point.x - box.left;
    const dy = point.y - box.top;
    const resize = Math.abs(dx - box.side) <= 18 && Math.abs(dy - box.side) <= 18;
    if (!resize && (dx < 0 || dy < 0 || dx > box.side || dy > box.side)) {
        positionBox(point.x - box.side / 2, point.y - box.side / 2, box.side);
        box = cropBox();
        drawCrop();
    }
    drag = {point, box, resize, pointerId: event.pointerId};
    canvas.setPointerCapture(event.pointerId);
});

canvas.addEventListener("pointermove", (event) => {
    if (!drag || drag.pointerId !== event.pointerId) {
        return;
    }
    const point = pointerPosition(event);
    const dx = point.x - drag.point.x;
    const dy = point.y - drag.point.y;
    const {left, top, side} = drag.box;
    if (drag.resize) {
        const shortest = Math.min(canvas.width, canvas.height);
        const limit = Math.min(canvas.width - left, canvas.height - top);
        const next = Math.max(shortest / 3, Math.min(side + (dx + dy) / 2, limit));
        zoom.value = Math.ceil(shortest * 100 / next);
        positionBox(left, top, cropBox().side);
    } else {
        positionBox(left + dx, top + dy, side);
    }
    drawCrop();
});

canvas.addEventListener("lostpointercapture", (event) => {
    if (drag?.pointerId === event.pointerId) {
        drag = undefined;
    }
});

for (const control of [zoom, x, y]) {
    control.addEventListener("input", drawCrop);
}
