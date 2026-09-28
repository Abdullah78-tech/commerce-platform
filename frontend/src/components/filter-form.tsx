import Link from "next/link";

import { englishMessages } from "@/i18n/messages/en";
import type { SearchParameters } from "@/storefront/query";
import type {
  PublicCategory,
  PublicCollection,
  PublicCurrency,
} from "@/storefront/types";

function value(parameters: SearchParameters, key: string): string {
  const item = parameters[key];
  return (Array.isArray(item) ? item[0] : item) ?? "";
}

export function FilterForm({
  parameters,
  categories,
  collections,
  currency,
  action = "/products",
  lockedCategory,
  lockedCollection,
}: {
  parameters: SearchParameters;
  categories: PublicCategory[];
  collections: PublicCollection[];
  currency: PublicCurrency;
  action?: string;
  lockedCategory?: string;
  lockedCollection?: string;
}) {
  return (
    <form className="filter-panel" action={action} role="search">
      <div className="filter-heading">
        <h2>{englishMessages.products.filter}</h2>
        <Link href={action}>{englishMessages.products.clear}</Link>
      </div>
      <div className="filter-fields">
        <label className="field field-search">
          <span>{englishMessages.products.searchLabel}</span>
          <input
            type="search"
            name="q"
            maxLength={100}
            defaultValue={value(parameters, "q")}
            placeholder={englishMessages.products.searchPlaceholder}
          />
        </label>
        {!lockedCategory && (
          <label className="field">
            <span>{englishMessages.products.category}</span>
            <select
              name="category"
              defaultValue={value(parameters, "category")}
            >
              <option value="">All categories</option>
              {categories.map((item) => (
                <option key={item.slug} value={item.slug}>
                  {item.name}
                </option>
              ))}
            </select>
          </label>
        )}
        {!lockedCollection && (
          <label className="field">
            <span>{englishMessages.products.collection}</span>
            <select
              name="collection"
              defaultValue={value(parameters, "collection")}
            >
              <option value="">All collections</option>
              {collections.map((item) => (
                <option key={item.slug} value={item.slug}>
                  {item.name}
                </option>
              ))}
            </select>
          </label>
        )}
        <label className="field">
          <span>
            {englishMessages.products.minimumPrice} ({currency.code})
          </span>
          <input
            inputMode="decimal"
            name="min"
            maxLength={24}
            pattern="[0-9]+([.][0-9]+)?"
            defaultValue={value(parameters, "min")}
          />
        </label>
        <label className="field">
          <span>
            {englishMessages.products.maximumPrice} ({currency.code})
          </span>
          <input
            inputMode="decimal"
            name="max"
            maxLength={24}
            pattern="[0-9]+([.][0-9]+)?"
            defaultValue={value(parameters, "max")}
          />
        </label>
        <label className="field">
          <span>{englishMessages.products.attribute}</span>
          <input
            name="attribute"
            maxLength={200}
            pattern="[a-z0-9-]+:[^:]+"
            defaultValue={value(parameters, "attribute")}
            placeholder={englishMessages.products.attributeHint}
          />
        </label>
        <label className="field">
          <span>{englishMessages.products.sort}</span>
          <select
            name="sort"
            defaultValue={value(parameters, "sort") || "newest"}
          >
            <option value="newest">{englishMessages.products.newest}</option>
            <option value="name">{englishMessages.products.name}</option>
            <option value="price_asc">
              {englishMessages.products.priceAscending}
            </option>
            <option value="price_desc">
              {englishMessages.products.priceDescending}
            </option>
          </select>
        </label>
        <label className="checkbox-field">
          <input
            type="checkbox"
            name="available"
            value="true"
            defaultChecked={value(parameters, "available") === "true"}
          />
          <span>{englishMessages.products.availableOnly}</span>
        </label>
      </div>
      <button className="button button-primary filter-submit" type="submit">
        {englishMessages.products.apply}
      </button>
    </form>
  );
}
