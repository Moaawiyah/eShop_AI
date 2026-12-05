import type { components } from "./schema";

/** Response models, aliased from the generated OpenAPI schema (never copied). */
type Schemas = components["schemas"];

export type AttributeFacet = Schemas["AttributeFacet"];
export type AttributeSchema = Schemas["AttributeSchema"];
export type CategoryDetail = Schemas["CategoryDetailResponse"];
export type CategoryNode = Schemas["CategoryNode"];
export type CategoryRef = Schemas["CategoryRef"];
export type FacetValue = Schemas["FacetValue"];
export type Facets = Schemas["Facets"];
export type Image = Schemas["Image"];
export type Pagination = Schemas["Pagination"];
export type ProductDetail = Schemas["ProductDetailResponse"];
export type ProductList = Schemas["ProductListResponse"];
export type ProductSummary = Schemas["ProductSummary"];
export type PasswordChangeRequest = Schemas["PasswordChangeRequest"];
export type RegisterRequest = Schemas["RegisterRequest"];
export type RegisterResponse = Schemas["RegisterResponse"];
export type Review = Schemas["Review"];
export type Session = Schemas["SessionResponse"];
export type SessionUser = Schemas["UserResponse"];
export type SignInRequest = Schemas["SignInRequest"];
export type SignInResponse = Schemas["SignInResponse"];
export type Specification = Schemas["Specification"];
export type Availability = ProductSummary["availability"];
