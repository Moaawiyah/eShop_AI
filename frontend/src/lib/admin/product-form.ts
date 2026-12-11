import { centsToDollarInput, parseDollarsToCents } from "@/lib/format/money";
import type {
  AdminAttribute,
  AdminProduct,
  ImageInput,
  ProductCreate,
  ProductUpdate,
} from "@/lib/api/models";

export type ImageDraft = {
  url: string;
  alt_text: string;
  attribution: string;
  license: string;
};

/** Everything is text while editing; conversion happens once, on submit. */
export type ProductFormValues = {
  sku: string;
  slug: string;
  name: string;
  description: string;
  brand: string;
  categoryId: string;
  price: string;
  listPrice: string;
  specs: Record<string, string>;
  images: ImageDraft[];
};

export type FormErrors = Record<string, string>;
type SpecValue = boolean | number | string;

export const MAX_PRICE_CENTS = 100_000_000;
export const MAX_IMAGES = 10;
const SKU = /^[A-Z0-9]+(?:-[A-Z0-9]+)*$/; // the backend's rule (catalog domain)
const SKU_MAX = 40;
const SLUG = /^[a-z0-9]+(?:-[a-z0-9]+)*$/;
const NUMBER = /^-?\d{1,9}(?:\.\d{1,3})?$/;

export const EMPTY_IMAGE: ImageDraft = {
  url: "",
  alt_text: "",
  attribution: "",
  license: "",
};

export function emptyProductForm(): ProductFormValues {
  return {
    sku: "",
    slug: "",
    name: "",
    description: "",
    brand: "",
    categoryId: "",
    price: "",
    listPrice: "",
    specs: {},
    images: [],
  };
}

export function valuesFromProduct(product: AdminProduct): ProductFormValues {
  return {
    sku: product.sku,
    slug: product.slug,
    name: product.name,
    description: product.description,
    brand: product.brand,
    categoryId: String(product.category_id),
    price: centsToDollarInput(product.price_cents),
    listPrice:
      product.list_price_cents === null
        ? ""
        : centsToDollarInput(product.list_price_cents),
    specs: Object.fromEntries(
      Object.entries(product.specifications).map(([key, value]) => [
        key,
        String(value),
      ]),
    ),
    images: product.images.map((image) => ({ ...image })),
  };
}

function isBlank(image: ImageDraft): boolean {
  return Object.values(image).every((part) => part.trim() === "");
}

function parseSpec(
  attribute: AdminAttribute,
  text: string,
): SpecValue | undefined {
  const value = text.trim();
  if (value === "") return undefined;
  if (attribute.data_type === "boolean") {
    return value === "true" ? true : value === "false" ? false : undefined;
  }
  if (attribute.data_type === "numeric") {
    return NUMBER.test(value) ? Number(value) : undefined;
  }
  return value;
}

/** Specifications to send: only the schema's attributes, only filled ones. */
export function specsPayload(
  values: ProductFormValues,
  attributes: readonly AdminAttribute[],
): Record<string, SpecValue> {
  const result: Record<string, SpecValue> = {};
  for (const attribute of attributes) {
    const value = parseSpec(attribute, values.specs[attribute.key] ?? "");
    if (value !== undefined) result[attribute.key] = value;
  }
  return result;
}

function validateSpecs(
  values: ProductFormValues,
  attributes: readonly AdminAttribute[],
  requireSpecs: boolean,
  errors: FormErrors,
): void {
  for (const attribute of attributes) {
    const text = (values.specs[attribute.key] ?? "").trim();
    const field = `spec.${attribute.key}`;
    if (text === "") {
      if (requireSpecs && attribute.required) errors[field] = "Required.";
    } else if (parseSpec(attribute, text) === undefined) {
      errors[field] =
        attribute.data_type === "numeric"
          ? "Enter a number with up to 3 decimals."
          : "Choose a valid value.";
    }
  }
}

function validateImages(images: readonly ImageDraft[], errors: FormErrors) {
  images.forEach((image, index) => {
    if (isBlank(image)) return;
    const url = image.url.trim();
    if (!url.startsWith("/demo/") && !url.startsWith("https://")) {
      errors[`image.${index}.url`] = "Use a /demo/ path or an https URL.";
    }
    if (image.alt_text.trim() === "") {
      errors[`image.${index}.alt_text`] = "Alt text is required.";
    }
    if (image.attribution.trim() === "") {
      errors[`image.${index}.attribution`] = "Attribution is required.";
    }
  });
}

function validPrice(text: string): boolean {
  const cents = parseDollarsToCents(text);
  return cents !== null && cents > 0 && cents <= MAX_PRICE_CENTS;
}

export function validateProduct(
  values: ProductFormValues,
  attributes: readonly AdminAttribute[],
  options: { creating: boolean; requireSpecs: boolean },
): FormErrors {
  const errors: FormErrors = {};
  if (options.creating) {
    const sku = values.sku.trim();
    if (sku === "") errors.sku = "Required.";
    else if (sku.length > SKU_MAX || !SKU.test(sku)) {
      errors.sku =
        "Use uppercase letters, digits and single hyphens (up to 40).";
    }
  }
  if (!SLUG.test(values.slug.trim())) {
    errors.slug = "Use lowercase letters, digits and single hyphens.";
  }
  if (values.name.trim() === "") errors.name = "Required.";
  if (values.brand.trim() === "") errors.brand = "Required.";
  if (values.categoryId === "") errors.categoryId = "Choose a category.";
  if (!validPrice(values.price)) {
    errors.price = "Enter a price like 19.99 (up to $1,000,000.00).";
  }
  if (values.listPrice.trim() !== "" && !validPrice(values.listPrice)) {
    errors.listPrice = "Enter a list price like 24.99, or leave it empty.";
  }
  validateSpecs(values, attributes, options.requireSpecs, errors);
  validateImages(values.images, errors);
  return errors;
}

function imagesPayload(images: readonly ImageDraft[]): ImageInput[] {
  return images
    .filter((image) => !isBlank(image))
    .map((image) => ({
      url: image.url.trim(),
      alt_text: image.alt_text.trim(),
      attribution: image.attribution.trim(),
      license: image.license.trim() || "Unspecified",
    }));
}

function common(
  values: ProductFormValues,
  attributes: readonly AdminAttribute[],
) {
  return {
    slug: values.slug.trim(),
    name: values.name.trim(),
    description: values.description.trim(),
    brand: values.brand.trim(),
    category_id: Number(values.categoryId),
    price_cents: parseDollarsToCents(values.price) ?? 0,
    list_price_cents:
      values.listPrice.trim() === ""
        ? null
        : parseDollarsToCents(values.listPrice),
    specifications: specsPayload(values, attributes),
    images: imagesPayload(values.images),
  };
}

export function toCreate(
  values: ProductFormValues,
  attributes: readonly AdminAttribute[],
): ProductCreate {
  return { sku: values.sku.trim(), ...common(values, attributes) };
}

export function toUpdate(
  values: ProductFormValues,
  attributes: readonly AdminAttribute[],
  updatedAt: string,
): ProductUpdate {
  return { updated_at: updatedAt, ...common(values, attributes) };
}
