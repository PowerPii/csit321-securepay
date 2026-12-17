import jsQR from "jsqr";
import { useEffect, useRef, useState } from "react";

/** Read a QR code from an image's pixels, or null. */
export function readQr(image: ImageData): string | null {
  return jsQR(image.data, image.width, image.height, { inversionAttempts: "dontInvert" })?.data ?? null;
}

function pixels(source: CanvasImageSource, width: number, height: number): ImageData | null {
  const canvas = document.createElement("canvas");
  // A large photo is scaled down: QR codes read fine at this size, and faster.
  const scale = Math.min(1, 1024 / Math.max(width, height));
  canvas.width = Math.max(1, Math.round(width * scale));
  canvas.height = Math.max(1, Math.round(height * scale));
  const context = canvas.getContext("2d", { willReadFrequently: true });
  if (!context) return null;
  context.drawImage(source, 0, 0, canvas.width, canvas.height);
  return context.getImageData(0, 0, canvas.width, canvas.height);
}

/** A picture of a QR code (a screenshot, or a photo), read in the page. */
export async function readQrFromFile(file: File): Promise<string | null> {
  const url = URL.createObjectURL(file);
  try {
    const image = new Image();
    image.src = url;
    await image.decode();
    const data = pixels(image, image.naturalWidth, image.naturalHeight);
    return data ? readQr(data) : null;
  } catch {
    return null;
  } finally {
    URL.revokeObjectURL(url);
  }
}

export function cameraAvailable(): boolean {
  return typeof navigator !== "undefined" && !!navigator.mediaDevices?.getUserMedia;
}

/** The back camera, read a few times a second until a QR code is found. The camera stops
 * as soon as a code is read, or when this closes. */
export function Camera({ onFound, onClose }: { onFound: (payload: string) => void; onClose: () => void }) {
  const video = useRef<HTMLVideoElement>(null);
  const [problem, setProblem] = useState<string | null>(null);

  useEffect(() => {
    let stream: MediaStream | null = null;
    let timer = 0;
    let stopped = false;

    function stop() {
      stopped = true;
      window.clearInterval(timer);
      stream?.getTracks().forEach((t) => t.stop());
    }

    navigator.mediaDevices
      .getUserMedia({ video: { facingMode: "environment" }, audio: false })
      .then(async (s) => {
        stream = s;
        if (stopped || !video.current) return stop();
        video.current.srcObject = s;
        await video.current.play().catch(() => undefined);
        timer = window.setInterval(() => {
          const v = video.current;
          if (!v || v.readyState < 2 || !v.videoWidth) return;
          const data = pixels(v, v.videoWidth, v.videoHeight);
          const found = data && readQr(data);
          if (found) {
            stop();
            onFound(found);
          }
        }, 250);
      })
      .catch(() => setProblem("The camera can't be opened. Allow camera access, or upload a picture of the code."));
    return stop;
  }, [onFound]);

  return (
    <div className="camera">
      {problem ? (
        <p className="alert" role="alert">
          {problem}
        </p>
      ) : (
        <>
          <video ref={video} className="camera-view" muted playsInline aria-label="Camera" />
          <p className="tiny muted" role="status">
            Point the camera at a PayNow QR code.
          </p>
        </>
      )}
      <button type="button" className="btn small" onClick={onClose}>
        Close camera
      </button>
    </div>
  );
}
