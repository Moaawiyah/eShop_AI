import { execFile } from "node:child_process";
import { randomBytes } from "node:crypto";
import { promisify } from "node:util";

import { type Customer, uniqueEmail, uniquePassword } from "./env";

const run = promisify(execFile);

/**
 * Creates a synthetic administrator with the operator command, inside the running backend container:
 * `docker compose exec -T -e ESHOP_ADMIN_PASSWORD backend python -m app.manage create-admin ...`.
 *
 * - The stack is selected through the standard Compose variables (`COMPOSE_PROJECT_NAME`,
 *   `COMPOSE_FILE`, `COMPOSE_ENV_FILES`), so CI and a local disposable stack use the same code.
 * - The password is random per account and reaches the container only through the environment of the
 *   `docker` process (`-e NAME` without a value), never through argv or a file.
 * - The email is unique per call, so the setup is idempotent on a reused stack.
 */
export async function createAdminAccount(): Promise<Customer> {
  const admin: Customer = {
    email: uniqueEmail("e2e-admin"),
    password: uniquePassword(),
    name: `E2E Admin ${randomBytes(2).toString("hex")}`,
  };
  const args = [
    "compose",
    "exec",
    "-T",
    "-e",
    "ESHOP_ADMIN_PASSWORD",
    "backend",
    "python",
    "-m",
    "app.manage",
    "create-admin",
    "--email",
    admin.email,
    "--display-name",
    admin.name,
  ];
  try {
    await run("docker", args, {
      env: { ...process.env, ESHOP_ADMIN_PASSWORD: admin.password },
      timeout: 60_000,
    });
  } catch (error) {
    const { stderr } = error as { stderr?: string };
    throw new Error(
      "Could not create an administrator with `docker compose exec backend python -m app.manage " +
        "create-admin`. Set COMPOSE_PROJECT_NAME, COMPOSE_FILE and COMPOSE_ENV_FILES for the stack " +
        `under test (see tests/e2e/README.md). ${stderr?.slice(-400) ?? ""}`,
    );
  }
  return admin;
}
