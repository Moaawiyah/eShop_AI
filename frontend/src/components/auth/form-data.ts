/** A text field from `FormData`; files and missing values become "". */
export function formString(data: FormData, name: string): string {
  const value = data.get(name);
  return typeof value === "string" ? value : "";
}
