import {
  PlaceholderPage,
  placeholderMetadata,
} from "@/components/admin/placeholder-page";

export const metadata = placeholderMetadata("Products");

export default function AdminProductsPage() {
  return <PlaceholderPage title="Products" permission="catalog.read" />;
}
