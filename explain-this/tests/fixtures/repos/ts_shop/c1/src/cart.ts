export interface Item {
  sku: string;
  priceCents: number;
  qty: number;
}

export class Cart {
  items: Item[] = [];

  subtotal(): number {
    return this.items.reduce((sum, it) => sum + it.priceCents * it.qty, 0);
  }
}
