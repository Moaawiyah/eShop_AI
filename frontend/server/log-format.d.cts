export type LogRecord = {
  level: "DEBUG" | "INFO" | "WARNING" | "ERROR";
  logger: string;
  event: string;
  correlationId?: string | null;
  extra?: Record<string, unknown>;
};
export declare function formatLine(record: LogRecord): string;
export declare function writeLine(line: string, done?: () => void): void;
export declare function errorFields(error: unknown): Record<string, unknown>;
