import { cartTotal, Item } from "./cart";
import { list } from "../cart.js";

export function pay(items: Item[]): string {
  return `${list(items).length} lines, ${cartTotal(items).toFixed(2)}`;
}
