import { execFile } from "node:child_process";
import { promisify } from "node:util";

const run = promisify(execFile);

/** Backend origin for `/health/*` (never proxied by the frontend); the published backend port. */
export const BACKEND_URL = process.env.E2E_BACKEND_URL ?? "http://127.0.0.1:8000";

/**
 * Compose control for the resilience specs (SHOP-078). The stack is selected through the standard
 * Compose variables (`COMPOSE_PROJECT_NAME`, `COMPOSE_FILE`, `COMPOSE_ENV_FILES`), exactly like
 * `admin-account.ts`, so CI and a local disposable stack share the code. Only the named service of
 * that project is touched. No value is ever read from the environment files by this helper.
 */
async function docker(args: string[]): Promise<string> {
  try {
    const { stdout } = await run("docker", args, { timeout: 90_000 });
    return stdout;
  } catch (error) {
    const { stderr } = error as { stderr?: string };
    throw new Error(
      `docker ${args.slice(0, 3).join(" ")} failed. Set COMPOSE_PROJECT_NAME, COMPOSE_FILE and ` +
        `COMPOSE_ENV_FILES for the stack under test (tests/e2e/README.md). ${stderr?.slice(-300) ?? ""}`,
    );
  }
}

export type Service = "redis" | "postgres" | "worker" | "backend";

export const stop = (service: Service) => docker(["compose", "stop", service]);
export const start = (service: Service) => docker(["compose", "start", service]);
export const pause = (service: Service) => docker(["compose", "pause", service]);
export const unpause = (service: Service) => docker(["compose", "unpause", service]);

export type ServiceState = {
  status: string;
  paused: boolean;
  /** `healthy`, `unhealthy`, `starting` or `none` (no healthcheck). */
  health: string;
  restartCount: number;
};

/** The container of a service of this project, from `docker inspect` (the one source of truth). */
export async function inspectService(service: Service): Promise<ServiceState> {
  const id = (await docker(["compose", "ps", "-q", service])).trim();
  if (id === "") throw new Error(`service ${service} has no container`);
  const out = await docker([
    "inspect",
    "--format",
    "{{.State.Status}}|{{.State.Paused}}|{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}|{{.RestartCount}}",
    id,
  ]);
  const [status = "", paused = "", health = "", restarts = "0"] = out.trim().split("|");
  return { status, paused: paused === "true", health, restartCount: Number(restarts) };
}

/**
 * Puts the stack back (start Redis, unpause PostgreSQL) whatever state a failed test left it in.
 * Both commands are no-ops on a healthy service.
 */
export async function restoreStack(): Promise<void> {
  await start("redis").catch(() => undefined);
  await unpause("postgres").catch(() => undefined);
}

/** A single `psql` query as the bootstrap superuser, inside the PostgreSQL container (read-only use). */
export async function psql(sql: string): Promise<string> {
  const out = await docker([
    "compose",
    "exec",
    "-T",
    "postgres",
    "psql",
    "-U",
    "postgres",
    "-d",
    process.env.POSTGRES_DB ?? "eshop",
    "-tA",
    "-c",
    sql,
  ]);
  return out.trim();
}

export type ContainerSearch = { status: number; limited: boolean };

/**
 * Sends `times` GET requests from inside a container of the stack, i.e. as a visitor with another
 * network address than the browser. `limited` is true when the answer is the API's 429 or the
 * storefront page that explains it.
 */
export async function getFromContainer(
  service: Service,
  url: string,
  times: number,
  headers: Record<string, string> = {},
): Promise<ContainerSearch[]> {
  const script = `
import json, sys, urllib.error, urllib.request
url, times, headers = sys.argv[1], int(sys.argv[2]), json.loads(sys.argv[3])
results = []
for _ in range(times):
    request = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            status, body = response.status, response.read().decode()
    except urllib.error.HTTPError as error:
        status, body = error.code, ""
    results.append({"status": status, "limited": status == 429 or "Too many searches" in body})
print(json.dumps(results))
`;
  const args = [url, String(times), JSON.stringify(headers)];
  const out = await docker(["compose", "exec", "-T", service, "python", "-c", script, ...args]);
  return JSON.parse(out) as ContainerSearch[];
}
