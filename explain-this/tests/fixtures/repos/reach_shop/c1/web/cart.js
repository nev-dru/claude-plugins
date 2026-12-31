export function list(items) {
  return items.map((item) => `${item.qty} x ${item.name}`);
}

export function run(cart) {
  return list(cart.items).join("\n");
}
