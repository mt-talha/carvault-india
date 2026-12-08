export interface SearchFilters {
  makes: string[];
  models: string[];
  body_types: string[];
  fuels: string[];
  transmissions: string[];
  min_price_inr: number | null;
  max_price_inr: number | null;
  max_emi_inr: number | null;
  min_year: number | null;
  max_year: number | null;
  max_kms: number | null;
  max_owners: number | null;
  min_efficiency: number | null;
  colors?: string[];
  unregistered_only?: boolean;
  seven_seater_only?: boolean;
  cities: string[];
  metros: string[];
  dealer_types: string[];
  sources: string[];
  rto_states: string[];
  has_price_drop_only: boolean;
  great_deals_only: boolean;
  certified_only: boolean;
  include_reserved: boolean;
  include_sold: boolean;
  include_unpriced: boolean;
  text_query: string | null;
  sort_by: string;
}

export const EMPTY_FILTERS: SearchFilters = {
  makes: [],
  models: [],
  body_types: [],
  fuels: [],
  transmissions: [],
  min_price_inr: null,
  max_price_inr: null,
  max_emi_inr: null,
  min_year: null,
  max_year: null,
  max_kms: null,
  max_owners: null,
  min_efficiency: null,
  colors: [],
  unregistered_only: false,
  seven_seater_only: false,
  cities: [],
  metros: [],
  dealer_types: [],
  sources: [],
  rto_states: [],
  has_price_drop_only: false,
  great_deals_only: false,
  certified_only: false,
  include_reserved: true,
  include_sold: false,
  include_unpriced: false,
  text_query: null,
  sort_by: "relevance",
};

export interface CarCard {
  ref: string;
  source: string;
  listing_id: string;
  dealer_type: "local" | "aggregator" | string;
  url: string;
  title: string;
  make: string | null;
  model: string | null;
  body_type: string | null;
  fuel_type: string | null;
  transmission: string | null;
  gearbox_detail: string | null;
  year: number | null;
  kms: number | null;
  owner_number: number | null;
  ownership: string | null;
  color: string | null;
  rto: string | null;
  city: string | null;
  metro: string | null;
  location: string | null;
  price_inr: number | null;
  price_raw: string | null;
  market_price_inr: number | null;
  savings_inr: number | null;
  emi_est_inr: number | null;
  status: string;
  availability: string;
  is_certified: boolean;
  efficiency_value?: number | null;
  efficiency_unit?: string | null;
  efficiency_source?: string | null;
  arai_efficiency_value?: number | null;
  arai_efficiency_unit?: string | null;
  arai_efficiency_source?: string | null;
  user_efficiency_value?: number | null;
  user_efficiency_unit?: string | null;
  user_efficiency_source?: string | null;
  canonical_reg_no?: string | null;
  also_listed_on?: Array<{
    ref: string;
    source: string;
    listing_id: string;
    price_inr?: number | null;
    city?: string | null;
    url?: string;
  }>;
  cohort_median_inr?: number | null;
  price_vs_market_pct?: number | null;
  deal_badge?: "Great Deal" | "Fair Price" | "Above Market" | string | null;
  cohort_size?: number | null;
  image_url: string | null;
}

export interface CarDetails extends CarCard {
  make_month_year: string | null;
  registration_number: string | null;
  registration_type: string | null;
  insurance_type: string | null;
  insurance_validity: string | null;
  description: string | null;
  warranty: string | null;
  modifications: string | null;
  video_url: string | null;
  contact_phone: string | null;
  whatsapp_url: string | null;
  gallery_images: string[];
  benefits: string[];
  features: Record<string, unknown>;
  specs: Record<string, unknown>;
  price_history: Array<{ price_inr: number | null; price_raw: string | null; recorded_at: string }>;
}

export interface FacetItem {
  value: string;
  count: number;
}

export interface Facets {
  fuels?: FacetItem[];
  transmissions?: FacetItem[];
  body_types?: FacetItem[];
  cities?: FacetItem[];
  metros?: FacetItem[];
  makes?: FacetItem[];
  dealer_types?: FacetItem[];
}

export interface AmbiguityFlag {
  type: "possible_emi_vs_lakh";
  raw_amount: number;
  emi_option: { max_emi_inr: number; match_count: number };
  lakh_option: { max_price_inr: number; match_count: number };
}

export interface QuestionOption {
  label: string;
  description?: string;
}

export interface FollowupQuestion {
  id: string;
  question: string;
  multi_select: boolean;
  options: QuestionOption[];
}

export interface ChatTurn {
  id: string;
  role: "user" | "assistant";
  content: string;
  candidates?: CarCard[];
  totalMatches?: number;
  filters?: Partial<SearchFilters>;
  ambiguity?: AmbiguityFlag[];
  questions?: FollowupQuestion[];
  suggestions?: string[];
}

export interface ChatHistorySummary {
  session_id: string;
  title: string;
  turn_count: number;
  updated_at: string;
  preview: string;
  filters?: Partial<SearchFilters>;
}

export interface ChatHistoryThread {
  session_id: string;
  title: string;
  filters?: Partial<SearchFilters>;
  turns: ChatTurn[];
}

export interface HighlightsPayload {
  price_drops: CarCard[];
  great_deals: CarCard[];
  fresh_arrivals: CarCard[];
  stats: {
    total_active: number;
    total_price_drops: number;
    total_great_deals: number;
    last_crawl_at: string | null;
    db_engine: string;
  };
}
