export function sellerTierLabel(dealerType: string | null | undefined): string {
  return dealerType === "aggregator" ? "National Hub" : "Local Showroom";
}

const DEALER_LABELS: Record<string, string> = {
  cars24: "Cars24",
  spinny: "Spinny",
  carwale: "CarWale",
  carstreet: "Car Street",
  bigboytoyz: "Big Boy Toyz",
  autobest: "Autobest Emperio",
  autolounge: "Auto Lounge",
  luxuryride: "Luxury Ride",
  luxurymotorz: "Luxury Motorz",
  luxemoto: "Luxe Moto",
  jollymotors: "Jolly Motors",
  kamdhenucars: "Kamdhenu Cars",
  navinmotors: "Navin Motors",
  bestmotors: "Best Motors",
  carmax: "CarMax Surat",
  rkmotors: "RK Motors",
  hariramcars: "Hariram Motors",
  cherishcars: "Cherish Cars",
  elitecarz: "EliteCarz",
  newfairdealcarbazar: "New Fair Deal Car Bazar",
  mycar: "MyCar",
  ascars: "AS Cars",
  harmanmotors: "Harman Motors",
};

export function dealerLabel(
  source: string | null | undefined,
  dealerType?: string | null | undefined
): string {
  if (source) {
    const key = source.trim().toLowerCase();
    if (DEALER_LABELS[key]) return DEALER_LABELS[key];
    return titleCase(key);
  }
  return sellerTierLabel(dealerType);
}

export function formatInrShort(amount: number | null | undefined): string {
  if (!amount || amount <= 0) return "Price on Request";
  if (amount >= 10_000_000) {
    return `₹${(amount / 10_000_000).toFixed(2)} Cr`;
  }
  if (amount >= 100_000) {
    return `₹${(amount / 100_000).toFixed(2)} L`;
  }
  return `₹${amount.toLocaleString("en-IN")}`;
}

export function formatEmi(emi: number | null | undefined): string {
  if (!emi || emi <= 0) return "";
  return `₹${emi.toLocaleString("en-IN")}/mo`;
}

export function formatKms(kms: number | null | undefined): string {
  if (kms === null || kms === undefined) return "—";
  return `${kms.toLocaleString("en-IN")} km`;
}

export function formatEfficiency(
  val: number | null | undefined,
  unit: string | null | undefined
): string {
  if (val === null || val === undefined || val <= 0) return "";
  if (unit === "km_range") return `${Math.round(val)} km range`;
  if (unit === "km/kg") return `${val} km/kg`;
  return `${val} km/l`;
}

export function formatDualEfficiency(car: {
  efficiency_value?: number | null;
  efficiency_unit?: string | null;
  arai_efficiency_value?: number | null;
  arai_efficiency_unit?: string | null;
  user_efficiency_value?: number | null;
  user_efficiency_unit?: string | null;
}): string {
  const arai = formatEfficiency(
    car.arai_efficiency_value ?? car.efficiency_value,
    car.arai_efficiency_unit ?? car.efficiency_unit
  );
  const user = formatEfficiency(car.user_efficiency_value, car.user_efficiency_unit);
  if (arai && user && arai !== user) {
    return `ARAI ${arai} · User ${user}`;
  }
  if (arai) return arai;
  if (user) return `User ${user}`;
  return "";
}

export function titleCase(val: string | null | undefined): string {
  if (!val) return "—";
  return val
    .split(/[\s_-]+/)
    .map((w) => (w.length <= 3 && w === w.toUpperCase() ? w : w.charAt(0).toUpperCase() + w.slice(1)))
    .join(" ");
}

export function ownerLabel(ownerNumber: number | null | undefined, raw: string | null | undefined): string {
  if (ownerNumber === 1) return "1st Owner";
  if (ownerNumber === 2) return "2nd Owner";
  if (ownerNumber === 3) return "3rd Owner";
  if (ownerNumber && ownerNumber > 3) return `${ownerNumber}th Owner`;
  return raw || "—";
}

export function calculateMonthlyEmi(price: number, downPct: number, ratePct: number, months: number): number {
  const principal = Math.max(0, price * (1 - downPct / 100));
  if (principal === 0 || months <= 0) return 0;
  const r = ratePct / 100 / 12;
  if (r === 0) return Math.round(principal / months);
  const f = Math.pow(1 + r, months);
  return Math.round((principal * r * f) / (f - 1));
}
