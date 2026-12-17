export const EXPERIENCE_SELECT_CAMERA = "vl-experience-select-camera";

/** Ask the main screen to show this camera. Does not enable a disabled camera. */
export function requestExperienceCamera(cameraId: string) {
  window.dispatchEvent(new CustomEvent<string>(EXPERIENCE_SELECT_CAMERA, { detail: cameraId }));
}
