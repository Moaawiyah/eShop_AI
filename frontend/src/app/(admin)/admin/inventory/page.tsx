import {
  PlaceholderPage,
  placeholderMetadata,
} from "@/components/admin/placeholder-page";

export const metadata = placeholderMetadata("Inventory");

export default function AdminInventoryPage() {
  return <PlaceholderPage title="Inventory" permission="inventory.read" />;
}
