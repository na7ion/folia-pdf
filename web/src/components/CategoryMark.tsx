import type { Category } from "../lib/tools";
import { Icon } from "./Icon";

/** The square category-coloured tile that marks a tool. */
export function CategoryMark({ category, icon, size = 40 }: { category: Category; icon: string; size?: number }) {
  return (
    <span
      className="inline-flex shrink-0 items-center justify-center rounded-[9px] text-white"
      style={{ width: size, height: size, background: `var(--color-cat-${category})` }}
      aria-hidden="true"
    >
      <Icon name={icon} size={Math.round(size * 0.55)} strokeWidth={1.8} />
    </span>
  );
}
