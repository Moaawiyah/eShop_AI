import { Button } from "@/components/ui/button";

type SuggestionsProps = {
  label: string;
  items: readonly string[];
  disabled?: boolean;
  onPick: (text: string) => void;
};

/** Suggested questions as buttons; picking one sends it as the next message. */
export function Suggestions({
  label,
  items,
  disabled,
  onPick,
}: SuggestionsProps) {
  if (items.length === 0) return null;
  return (
    <ul aria-label={label} className="flex flex-wrap gap-2">
      {items.map((text) => (
        <li key={text}>
          <Button
            type="button"
            variant="outline"
            disabled={disabled}
            onClick={() => onPick(text)}
            className="h-auto min-h-9 max-w-full rounded-full px-3 py-1.5 text-left whitespace-normal"
          >
            {text}
          </Button>
        </li>
      ))}
    </ul>
  );
}
