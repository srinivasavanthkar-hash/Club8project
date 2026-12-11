"use client";
/* Logo and icon images (no data hooks, so the ui primitives can use them). Files are used exactly as supplied
 * (next/image, proportional scaling only), always on white or very light surfaces. Rules: DESIGN_SYSTEM.md "Brand". */
import Image from "next/image";
import { BRANDS, type Brand, DEFAULT_BRAND } from "@/lib/brand";
import { cn } from "@/lib/utils";

/** Full logo at a given display width (px). Padded files are framed to their artwork without altering them. */
export function BrandLogo({ brand = DEFAULT_BRAND, width, priority, className }: { brand?: Brand; width: number; priority?: boolean; className?: string }) {
  const { logo } = brand;
  const f = logo.frame;
  if (!f) {
    return (
      <Image src={logo.src} alt={brand.alt} width={logo.width} height={logo.height} priority={priority}
        sizes={`${width}px`} className={cn("h-auto max-w-full", className)} style={{ width }} />
    );
  }
  const aw = f.x1 - f.x0;
  const ah = f.y1 - f.y0;
  return (
    <div className={cn("max-w-full overflow-hidden", className)} style={{ width, aspectRatio: `${aw} / ${ah}` }}>
      <Image
        src={logo.src} alt={brand.alt} width={logo.width} height={logo.height} priority={priority}
        sizes={`${Math.ceil((width * logo.width) / aw)}px`}
        className="h-auto max-w-none"
        style={{ width: `${(logo.width / aw) * 100}%`, marginLeft: `-${(f.x0 / aw) * 100}%`, marginTop: `-${(f.y0 / aw) * 100}%` }}
      />
    </div>
  );
}

/** Both brands together (Club8 first), at equal width, with a thin accent rule between them (OPEN_QUESTIONS 24:
 * the CRM shell shows Club8 and K8 together; receipts and letters stay branded per company). */
export function BothLogos({ width, direction = "column", priority, className }: { width: number; direction?: "row" | "column"; priority?: boolean; className?: string }) {
  const row = direction === "row";
  return (
    <div role="group" aria-label="Club8 Holidays and K8" className={cn("flex items-center", row ? "flex-row gap-4" : "flex-col gap-2", className)}>
      <BrandLogo brand={BRANDS.club8} width={width} priority={priority} />
      <span aria-hidden className={cn("shrink-0 rounded-full bg-accent", row ? "h-10 w-0.5" : "h-0.5 w-12")} />
      <BrandLogo brand={BRANDS.k8} width={width} priority={priority} />
    </div>
  );
}

/** Both brands' icons (collapsed sidebar, mobile top bar, empty and error pages). */
export function BothIcons({ size, direction = "row", decorative, className }: { size: number; direction?: "row" | "column"; decorative?: boolean; className?: string }) {
  return (
    <div role={decorative ? undefined : "group"} aria-label={decorative ? undefined : "Club8 Holidays and K8"}
      className={cn("flex items-center gap-1.5", direction === "column" && "flex-col", className)}>
      <BrandIcon brand={BRANDS.club8} size={size} decorative={decorative} />
      <BrandIcon brand={BRANDS.k8} size={size} decorative={decorative} />
    </div>
  );
}

/** Brand icon (provisional crops of the client's artwork). decorative = sits next to the brand name. */
export function BrandIcon({ brand = DEFAULT_BRAND, size, decorative, className }: { brand?: Brand; size: number; decorative?: boolean; className?: string }) {
  return (
    <Image src={brand.icon.src} alt={decorative ? "" : brand.alt} width={size} height={size} sizes={`${size}px`}
      className={cn("shrink-0", className)} style={{ width: size, height: size }} />
  );
}
