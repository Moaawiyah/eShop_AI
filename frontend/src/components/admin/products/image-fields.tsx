import { FormField } from "@/components/forms/form-field";
import { Button } from "@/components/ui/button";
import {
  EMPTY_IMAGE,
  MAX_IMAGES,
  type FormErrors,
  type ImageDraft,
} from "@/lib/admin/product-form";

type ImageFieldsProps = {
  images: readonly ImageDraft[];
  errors: FormErrors;
  disabled: boolean;
  onChange: (images: ImageDraft[]) => void;
};

const PARTS = [
  { key: "url", label: "Image URL" },
  { key: "alt_text", label: "Alt text" },
  { key: "attribution", label: "Attribution" },
  { key: "license", label: "License" },
] as const;

/** Image references only (no uploads): a /demo/ path or an allow-listed https URL. */
export function ImageFields({
  images,
  errors,
  disabled,
  onChange,
}: ImageFieldsProps) {
  const update = (index: number, patch: Partial<ImageDraft>) =>
    onChange(
      images.map((img, i) => (i === index ? { ...img, ...patch } : img)),
    );
  return (
    <div className="space-y-4">
      {images.length === 0 ? (
        <p className="text-sm text-muted-foreground">
          No images yet. A product needs at least one to be activated.
        </p>
      ) : null}
      {images.map((image, index) => (
        <fieldset key={index} className="rounded-xl border p-4">
          <legend className="px-1 text-sm font-medium">
            Image {index + 1}
          </legend>
          <div className="grid gap-4 sm:grid-cols-2">
            {PARTS.map(({ key, label }) => (
              <FormField
                key={key}
                name={`image.${index}.${key}`}
                label={label}
                autoComplete="off"
                value={image[key]}
                error={errors[`image.${index}.${key}`]}
                hint={
                  key === "license" ? "Defaults to Unspecified." : undefined
                }
                disabled={disabled}
                onChange={(event) =>
                  update(index, { [key]: event.target.value })
                }
              />
            ))}
          </div>
          {disabled ? null : (
            <Button
              type="button"
              variant="destructive"
              size="sm"
              className="mt-3"
              onClick={() => onChange(images.filter((_, i) => i !== index))}
            >
              Remove<span className="sr-only"> image {index + 1}</span>
            </Button>
          )}
        </fieldset>
      ))}
      {disabled || images.length >= MAX_IMAGES ? null : (
        <Button
          type="button"
          variant="outline"
          onClick={() => onChange([...images, { ...EMPTY_IMAGE }])}
        >
          Add image
        </Button>
      )}
    </div>
  );
}
