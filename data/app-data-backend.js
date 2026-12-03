import { createSQLiteDataBackend } from "./sqlite-data-backend.js";

export function createAppDataBackend(options) {
  return createSQLiteDataBackend(options);
}
