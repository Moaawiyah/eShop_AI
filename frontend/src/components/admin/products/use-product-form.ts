"use client";

import { useMemo, useRef, useState, type FormEvent } from "react";

import { catalogApi } from "@/lib/admin/api";
import { effectiveAttributes } from "@/lib/admin/catalog-tree";
import { adminErrorMessage, isStaleRecord } from "@/lib/admin/messages";
import {
  emptyProductForm,
  toCreate,
  toUpdate,
  validateProduct,
  valuesFromProduct,
  type FormErrors,
  type ProductFormValues,
} from "@/lib/admin/product-form";
import type { AdminCategory, AdminProduct } from "@/lib/api/models";

type Options = {
  product: AdminProduct | null;
  categories: readonly AdminCategory[];
  onSaved: (product: AdminProduct) => void;
};

/** Form state, validation and the create or update request for a product. */
export function useProductForm({ product, categories, onSaved }: Options) {
  const [values, setValues] = useState<ProductFormValues>(() =>
    product ? valuesFromProduct(product) : emptyProductForm(),
  );
  const [errors, setErrors] = useState<FormErrors>({});
  const [failure, setFailure] = useState<string | null>(null);
  const [stale, setStale] = useState(false);
  const [pending, setPending] = useState(false);
  const lock = useRef(false);
  const attributes = useMemo(
    () =>
      values.categoryId
        ? effectiveAttributes(categories, Number(values.categoryId))
        : [],
    [categories, values.categoryId],
  );

  const set = (patch: Partial<ProductFormValues>) =>
    setValues((current) => ({ ...current, ...patch }));
  const setSpec = (key: string, value: string) =>
    setValues((current) => ({
      ...current,
      specs: { ...current.specs, [key]: value },
    }));

  async function submit(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
    if (lock.current) return;
    const found = validateProduct(values, attributes, {
      creating: product === null,
      requireSpecs: product?.status === "active",
    });
    setErrors(found);
    setFailure(null);
    setStale(false);
    if (Object.keys(found).length > 0) {
      setFailure("Please fix the highlighted fields.");
      return;
    }
    lock.current = true;
    setPending(true);
    try {
      const saved = product
        ? await catalogApi.updateProduct(
            product.id,
            toUpdate(values, attributes, product.updated_at),
          )
        : await catalogApi.createProduct(toCreate(values, attributes));
      onSaved(saved);
    } catch (error) {
      setStale(isStaleRecord(error));
      setFailure(adminErrorMessage(error));
    } finally {
      lock.current = false;
      setPending(false);
    }
  }

  return {
    values,
    errors,
    failure,
    stale,
    pending,
    attributes,
    set,
    setSpec,
    submit,
  };
}
