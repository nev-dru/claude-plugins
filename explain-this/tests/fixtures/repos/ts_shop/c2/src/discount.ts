import { Cart } from "./cart";

export function applyDiscount(totalCents: number, percent: number): number {
  if (percent < 0 || percent > 50) {
    throw new Error("discount out of range");
  }
  return totalCents - Math.floor((totalCents * percent) / 100);
}

export function discountedTotal(cart: Cart, percent: number): number {
  return applyDiscount(cart.subtotal(), percent);
}
