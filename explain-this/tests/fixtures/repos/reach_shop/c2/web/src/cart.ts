export interface Item {
  name: string;
  price: number;
  qty: number;
}

export function cartTotal(items: Item[]): number {
  const sum = items.reduce((acc, item) => acc + item.price * item.qty, 0);
  return Math.round(sum * 100) / 100;
}
