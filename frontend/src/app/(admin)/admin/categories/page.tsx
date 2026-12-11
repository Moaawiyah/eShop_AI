import {
  PlaceholderPage,
  placeholderMetadata,
} from "@/components/admin/placeholder-page";

export const metadata = placeholderMetadata("Categories");

export default function AdminCategoriesPage() {
  return <PlaceholderPage title="Categories" permission="catalog.read" />;
}
