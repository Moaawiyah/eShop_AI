import { appendFileSync, mkdirSync } from "node:fs";
import { dirname } from "node:path";
import type { Browser, BrowserContext, ConsoleMessage } from "@playwright/test";

/**
 * What the browser writes during the suite, for the log leakage scan (SHOP-082, AC-036): console
 * messages of every level with their argument values, uncaught page errors, and failed or error
 * requests (URLs can carry secrets). One JSON line each, appended to `E2E_BROWSER_LOG`; nothing goes
 * to Playwright's output or report. Every run also writes a start line and a count, so a quiet browser
 * differs from a capture that never ran. Without the variable this does nothing.
 */
const file = process.env.E2E_BROWSER_LOG;
if (file) mkdirSync(dirname(file), { recursive: true });

type Capture = { finish: () => Promise<void> };

async function argumentValues(message: ConsoleMessage): Promise<unknown[]> {
  return Promise.all(
    message.args().map(async (handle) => {
      try {
        const value: unknown = await handle.jsonValue();
        return value instanceof Error ? value.stack : value;
      } catch {
        return undefined; // the page is gone; `text` was already written
      }
    }),
  );
}

/** Listens on every context this browser creates from now on, popups and extra pages included. */
export function captureBrowserOutput(browser: Browser, run: string): Capture {
  if (!file) return { finish: async () => {} };
  const counts = { console: 0, pageerror: 0, request: 0 };
  const pending = new Set<Promise<void>>();
  const write = (entry: Record<string, unknown>) =>
    appendFileSync(file, `${JSON.stringify(entry)}\n`, { mode: 0o600 });
  const settle = async () => void (await Promise.allSettled([...pending]));

  const listen = (context: BrowserContext) => {
    context.on("console", (message) => {
      counts.console += 1;
      const at = message.location().url;
      write({ console: message.type(), text: message.text(), at });
      const values = argumentValues(message).then((args) => {
        if (args.length > 0) write({ arguments: args });
      });
      pending.add(values.catch(() => {})); // a value JSON cannot hold
    });
    context.on("weberror", (webError) => {
      counts.pageerror += 1;
      const error = webError.error();
      write({ pageerror: error.stack || error.message || String(error) });
    });
    context.on("requestfailed", (request) => {
      counts.request += 1;
      write({ requestfailed: request.url(), error: request.failure()?.errorText });
    });
    context.on("response", (response) => {
      if (response.status() < 400) return;
      counts.request += 1;
      write({ status: response.status(), url: response.url() });
    });
    const close = context.close.bind(context);
    context.close = async (options) => {
      await settle(); // argument values can only be read while the page exists
      await close(options);
    };
  };

  const newContext = browser.newContext.bind(browser);
  browser.newContext = async (options) => {
    const context = await newContext(options);
    listen(context);
    return context;
  };
  write({ capture: "started", run });
  return {
    finish: async () => {
      await settle();
      write({ capture: "finished", run, ...counts });
      browser.newContext = newContext;
    },
  };
}
