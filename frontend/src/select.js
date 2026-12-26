/** @param {number[]} previous @param {number[]} all @param {number} index @param {number} anchor @param {boolean} shift */
export function range(previous, all, index, anchor, shift) {
  const next = new Set(previous);
  const add = !next.has(all[index]);
  const from = shift ? Math.min(anchor, index) : index,
    to = shift ? Math.max(anchor, index) : index;
  for (let i = from; i <= to; i++)
    if (add) next.add(all[i]);
    else next.delete(all[i]);
  return Array.from(next);
}
