import { ApiError } from "./http";

/** Only a 404 means the link is wrong; anything else (offline, a timeout, a server error)
 *  may pass, so the page offers to try again instead of calling a good link invalid. */
export const loadFailure = (err: unknown): "missing" | "failed" =>
  err instanceof ApiError && err.status === 404 ? "missing" : "failed";
