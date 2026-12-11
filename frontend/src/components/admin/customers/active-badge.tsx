import { Badge } from "@/components/ui/badge";

/** Active or disabled, as text (never colour alone). */
export function ActiveBadge({ active }: { active: boolean }) {
  return (
    <Badge variant={active ? "success" : "muted"}>
      {active ? "Active" : "Disabled"}
    </Badge>
  );
}
