"use client";

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import {
  Bookmark,
  Flame,
  GitCompareArrows,
  History,
  LayoutGrid,
  LogOut,
  Menu,
  RotateCcw,
  X,
} from "lucide-react";
import { AdvisorRail } from "@/components/AdvisorRail";
import { BrandMark } from "@/components/BrandMark";
import { CatalogDrawer } from "@/components/CatalogDrawer";
import { CompareModal } from "@/components/CompareModal";
import { GarageDrawer } from "@/components/GarageDrawer";
import { HighlightsDrawer } from "@/components/HighlightsDrawer";
import { HistoryDrawer } from "@/components/HistoryDrawer";
import { formatInrShort, titleCase } from "@/lib/format";
import {
  AmbiguityFlag,
  CarCard as CarCardType,
  ChatHistorySummary,
  ChatHistoryThread,
  ChatTurn,
  EMPTY_FILTERS,
  Facets,
  HighlightsPayload,
  SearchFilters,
} from "@/types/car";

const PAGE_SIZE = 24;
const HISTORY_STORAGE_KEY = "carvault_session_id";
const COMPARE_STORAGE_KEY = "carvault_compare_refs";
const SHORTLIST_STORAGE_KEY = "carvault_shortlist_refs";
const PENDING_ASK_KEY = "carvault_pending_ask";

const skipClosed = <P extends { open: boolean }>(prev: P, next: P): boolean =>
  !prev.open && !next.open;

const MemoCatalogDrawer = React.memo(CatalogDrawer, skipClosed);
const MemoHistoryDrawer = React.memo(HistoryDrawer, skipClosed);
const MemoGarageDrawer = React.memo(GarageDrawer, skipClosed);
const MemoHighlightsDrawer = React.memo(HighlightsDrawer, skipClosed);
const MemoCompareModal = React.memo(CompareModal, skipClosed);

function formatSyncTime(iso: string | null | undefined): string {
  if (!iso) return "PostgreSQL Live";
  const ms = Date.now() - Date.parse(iso);
  if (!Number.isFinite(ms) || ms < 0) return "Just synced";
  const mins = Math.floor(ms / 60000);
  if (mins < 1) return "Synced just now";
  if (mins < 60) return `Synced ${mins}m ago`;
  const hrs = Math.floor(mins / 60);
  if (hrs < 24) return `Synced ${hrs}h ago`;
  const days = Math.floor(hrs / 24);
  return `Synced ${days}d ago`;
}

function buildQueryParams(filters: SearchFilters, sessionId: string | null, page: number): string {
  const p = new URLSearchParams();
  if (filters.makes.length) p.set("makes", filters.makes.join(","));
  if (filters.models.length) p.set("models", filters.models.join(","));
  if (filters.body_types.length) p.set("body_types", filters.body_types.join(","));
  if (filters.fuels.length) p.set("fuels", filters.fuels.join(","));
  if (filters.transmissions.length) p.set("transmissions", filters.transmissions.join(","));
  if (filters.cities.length) p.set("cities", filters.cities.join(","));
  if (filters.metros.length) p.set("metros", filters.metros.join(","));
  if (filters.dealer_types.length) p.set("dealer_types", filters.dealer_types.join(","));
  if (filters.sources.length) p.set("sources", filters.sources.join(","));
  if (filters.rto_states.length) p.set("rto_states", filters.rto_states.join(","));
  if (filters.min_price_inr !== null) p.set("min_price_inr", String(filters.min_price_inr));
  if (filters.max_price_inr !== null) p.set("max_price_inr", String(filters.max_price_inr));
  if (filters.max_emi_inr !== null) p.set("max_emi_inr", String(filters.max_emi_inr));
  if (filters.min_year !== null) p.set("min_year", String(filters.min_year));
  if (filters.max_year !== null) p.set("max_year", String(filters.max_year));
  if (filters.max_kms !== null) p.set("max_kms", String(filters.max_kms));
  if (filters.max_owners !== null) p.set("max_owners", String(filters.max_owners));
  if (filters.min_efficiency !== null) p.set("min_efficiency", String(filters.min_efficiency));
  if (filters.colors?.length) p.set("colors", filters.colors.join(","));
  if (filters.unregistered_only) p.set("unregistered_only", "true");
  if (filters.seven_seater_only) p.set("seven_seater_only", "true");
  if (filters.has_price_drop_only) p.set("has_price_drop_only", "true");
  if (filters.great_deals_only) p.set("great_deals_only", "true");
  if (filters.certified_only) p.set("certified_only", "true");
  if (filters.text_query) p.set("text_query", filters.text_query);
  if (filters.sort_by && filters.sort_by !== "relevance") p.set("sort_by", filters.sort_by);
  if (sessionId) p.set("session_id", sessionId);
  p.set("limit", String(PAGE_SIZE));
  p.set("offset", String(Math.max(0, page - 1) * PAGE_SIZE));
  return p.toString();
}

export default function ShowroomPage() {
  const router = useRouter();
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [filters, setFilters] = useState<SearchFilters>(EMPTY_FILTERS);
  const [searchDraft, setSearchDraft] = useState("");
  const [page, setPage] = useState(1);
  const [cars, setCars] = useState<CarCardType[]>([]);
  const [totalMatches, setTotalMatches] = useState(0);
  const [facets, setFacets] = useState<Facets>({});
  const [loadingGrid, setLoadingGrid] = useState(true);

  const [turns, setTurns] = useState<ChatTurn[]>([]);
  const [isStreaming, setIsStreaming] = useState(false);
  const [statusText, setStatusText] = useState<string | null>(null);

  const [compareRefs, setCompareRefs] = useState<string[]>([]);
  const [compareOpen, setCompareOpen] = useState(false);
  const [shortlistRefs, setShortlistRefs] = useState<string[]>([]);
  const [shortlistCars, setShortlistCars] = useState<CarCardType[]>([]);
  const [garageOpen, setGarageOpen] = useState(false);
  const [loadingGarage, setLoadingGarage] = useState(false);
  const [highlightsOpen, setHighlightsOpen] = useState(false);
  const [highlightsTab, setHighlightsTab] = useState<"drops" | "deals" | "fresh">("drops");
  const [highlightsData, setHighlightsData] = useState<HighlightsPayload | null>(null);
  const [loadingHighlights, setLoadingHighlights] = useState(false);
  const [catalogOpen, setCatalogOpen] = useState(false);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [historyItems, setHistoryItems] = useState<ChatHistorySummary[]>([]);
  const [loadingHistory, setLoadingHistory] = useState(false);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [authEnabled, setAuthEnabled] = useState(false);
  const abortRef = useRef<AbortController | null>(null);
  const chatAbortRef = useRef<AbortController | null>(null);
  const filtersRef = useRef<SearchFilters>(EMPTY_FILTERS);
  filtersRef.current = filters;
  const reqSeqRef = useRef(0);
  const startupRef = useRef(false);

  useEffect(() => {
    if (!mobileMenuOpen) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") setMobileMenuOpen(false);
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [mobileMenuOpen]);

  const fetchCars = useCallback(
    async (nextFilters: SearchFilters, sid: string | null, nextPage: number = 1) => {
      abortRef.current?.abort();
      const controller = new AbortController();
      abortRef.current = controller;
      const reqId = ++reqSeqRef.current;
      setLoadingGrid(true);
      try {
        const qs = buildQueryParams(nextFilters, sid, nextPage);
        const res = await fetch(`/api/cars?${qs}`, { signal: controller.signal });
        if (reqId !== reqSeqRef.current) return;
        if (res.status === 401) {
          router.replace("/login");
          return;
        }
        if (!res.ok) return;
        const data = await res.json();
        if (reqId !== reqSeqRef.current) return;
        setCars(data.items || []);
        setTotalMatches(data.total_matches ?? 0);
        setFacets(data.facets || {});
      } catch (err) {
        if ((err as Error)?.name === "AbortError") return;
      } finally {
        if (reqId === reqSeqRef.current) {
          setLoadingGrid(false);
        }
      }
    },
    [router]
  );

  const fetchHistoryList = useCallback(async () => {
    setLoadingHistory(true);
    try {
      const res = await fetch("/api/history", { cache: "no-store" });
      if (res.status === 401) {
        router.replace("/login");
        return;
      }
      if (!res.ok) return;
      const data = await res.json();
      setHistoryItems(data.items || []);
    } catch {
      // ignore transient network errors
    } finally {
      setLoadingHistory(false);
    }
  }, [router]);

  const loadHistoryThread = useCallback(
    async (sid: string): Promise<{ ok: boolean; sessionId?: string; filters?: SearchFilters }> => {
      try {
        const res = await fetch(`/api/history/${encodeURIComponent(sid)}`, { cache: "no-store" });
        if (res.status === 401) {
          router.replace("/login");
          return { ok: false };
        }
        if (!res.ok) {
          if (typeof window !== "undefined") {
            window.localStorage.removeItem(HISTORY_STORAGE_KEY);
          }
          return { ok: false };
        }
        const data = (await res.json()) as ChatHistoryThread;
        const restoredFilters: SearchFilters = { ...EMPTY_FILTERS, ...(data.filters || {}) };
        setSessionId(data.session_id);
        setTurns(data.turns || []);
        setFilters(restoredFilters);
        setSearchDraft(restoredFilters.text_query || "");
        setPage(1);
        if (typeof window !== "undefined") {
          window.localStorage.setItem(HISTORY_STORAGE_KEY, data.session_id);
        }
        await fetchCars(restoredFilters, data.session_id, 1);
        return { ok: true, sessionId: data.session_id, filters: restoredFilters };
      } catch {
        return { ok: false };
      }
    },
    [fetchCars, router]
  );

  const handleOpenHistory = () => {
    setHistoryOpen(true);
    fetchHistoryList();
  };

  const handleDeleteHistory = async (sid: string) => {
    const res = await fetch(`/api/history/${encodeURIComponent(sid)}`, { method: "DELETE" }).catch(() => null);
    if (res && res.ok) {
      setHistoryItems((prev) => prev.filter((item) => item.session_id !== sid));
      if (sessionId === sid) {
        setSessionId(null);
        setTurns([]);
        if (typeof window !== "undefined") {
          window.localStorage.removeItem(HISTORY_STORAGE_KEY);
        }
        fetchCars(EMPTY_FILTERS, null, 1);
        setFilters(EMPTY_FILTERS);
        setSearchDraft("");
      }
    }
  };

  const fetchHighlights = useCallback(async () => {
    setLoadingHighlights(true);
    try {
      const resp = await fetch("/api/highlights?limit=12", { cache: "no-store" });
      if (resp.ok) {
        const d = (await resp.json()) as HighlightsPayload;
        setHighlightsData(d);
      }
    } catch {
      // ignore highlights error
    } finally {
      setLoadingHighlights(false);
    }
  }, []);

  useEffect(() => {
    if (startupRef.current) return;
    startupRef.current = true;
    if (typeof window !== "undefined") {
      try {
        const savedCmp = window.sessionStorage.getItem(COMPARE_STORAGE_KEY);
        if (savedCmp) {
          const parsed = JSON.parse(savedCmp);
          if (Array.isArray(parsed)) setCompareRefs(parsed);
        }
        const savedGarage = window.localStorage.getItem(SHORTLIST_STORAGE_KEY);
        if (savedGarage) {
          const parsedG = JSON.parse(savedGarage);
          if (Array.isArray(parsedG)) setShortlistRefs(parsedG);
        }
      } catch {
        // ignore storage errors
      }
    }
    fetchHighlights();
    const init = async () => {
      const savedSid = typeof window !== "undefined" ? window.localStorage.getItem(HISTORY_STORAGE_KEY) : null;
      let activeSid: string | null = null;
      let activeF: SearchFilters = EMPTY_FILTERS;
      if (savedSid) {
        const res = await loadHistoryThread(savedSid);
        if (res.ok && res.sessionId) {
          activeSid = res.sessionId;
          activeF = res.filters || EMPTY_FILTERS;
        } else {
          await fetchCars(EMPTY_FILTERS, null, 1);
        }
      } else {
        await fetchCars(EMPTY_FILTERS, null, 1);
      }
      if (typeof window !== "undefined") {
        const rawAsk = window.sessionStorage.getItem(PENDING_ASK_KEY);
        if (rawAsk) {
          window.sessionStorage.removeItem(PENDING_ASK_KEY);
          try {
            const pending = JSON.parse(rawAsk) as { prompt?: string; focused_ref?: string };
            if (pending.prompt) {
              await sendMessage(pending.prompt, activeF, pending.focused_ref, activeSid);
            }
          } catch {
            // ignore
          }
        }
      }
    };
    init();
    fetch("/api/auth/status")
      .then((r) => (r.ok ? r.json() : { authEnabled: false }))
      .then((d) => setAuthEnabled(Boolean(d.authEnabled)))
      .catch(() => {});
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const applyManualFilters = useCallback(
    (next: SearchFilters, nextPage: number = 1) => {
      setFilters(next);
      setSearchDraft(next.text_query || "");
      setPage(nextPage);
      fetchCars(next, sessionId, nextPage);
    },
    [fetchCars, sessionId]
  );

  useEffect(() => {
    if (!catalogOpen) return;
    const trimmed = searchDraft.trim();
    const current = (filtersRef.current.text_query || "").trim();
    if (trimmed === current) return;
    const timer = setTimeout(() => {
      applyManualFilters({ ...filtersRef.current, text_query: trimmed || null });
    }, 280);
    return () => clearTimeout(timer);
  }, [searchDraft, catalogOpen, applyManualFilters]);

  const changePage = (nextPage: number) => {
    setPage(nextPage);
    fetchCars(filters, sessionId, nextPage);
  };

  const stopStreaming = useCallback(() => {
    chatAbortRef.current?.abort();
    chatAbortRef.current = null;
  }, []);

  const sendMessage = async (
    message: string,
    overrideFilters?: SearchFilters,
    focusedRef?: string,
    sessionOverride?: string | null
  ) => {
    chatAbortRef.current?.abort();
    const controller = new AbortController();
    chatAbortRef.current = controller;

    const active = overrideFilters ?? filters;
    const effectiveSid = sessionOverride !== undefined ? sessionOverride : sessionId;
    const userTurn: ChatTurn = { id: `u-${Date.now()}`, role: "user", content: message };
    const assistantId = `a-${Date.now()}`;
    const assistantTurn: ChatTurn = { id: assistantId, role: "assistant", content: "" };

    setTurns((prev) => [...prev, userTurn, assistantTurn]);
    setIsStreaming(true);
    setStatusText("Mulling it over...");

    try {
      const resp = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        signal: controller.signal,
        body: JSON.stringify({
          session_id: effectiveSid,
          message,
          active_filters: active,
          focused_ref: focusedRef,
        }),
      });

      if (resp.status === 401) {
        router.replace("/login");
        return;
      }

      if (!resp.ok || !resp.body) {
        const msg = await resp.text().catch(() => "Request failed");
        setTurns((prev) =>
          prev.map((t) => (t.id === assistantId ? { ...t, content: `Error: ${msg}` } : t))
        );
        return;
      }

      const reader = resp.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      let currentEvent = "message";

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });

        const lines = buffer.split("\n");
        buffer = lines.pop() ?? "";

        for (const rawLine of lines) {
          const line = rawLine.trimEnd();
          if (!line) {
            currentEvent = "message";
            continue;
          }
          if (line.startsWith(":")) continue;
          if (line.startsWith("event:")) {
            currentEvent = line.slice(6).trim();
            continue;
          }
          if (!line.startsWith("data:")) continue;
          let payload: any;
          try {
            payload = JSON.parse(line.slice(5).trim());
          } catch {
            continue;
          }

          if (currentEvent === "session" && payload.session_id) {
            setSessionId(payload.session_id);
            if (typeof window !== "undefined") {
              window.localStorage.setItem(HISTORY_STORAGE_KEY, payload.session_id);
            }
          } else if (currentEvent === "status") {
            setStatusText(payload.message);
          } else if (currentEvent === "state") {
            setFilters(payload.filters);
            setSearchDraft(payload.filters?.text_query || "");
            setTotalMatches(payload.total_matches ?? 0);
            setPage(1);
            if (payload.facets) setFacets(payload.facets);
            setTurns((prev) =>
              prev.map((t) =>
                t.id === assistantId
                  ? { ...t, totalMatches: payload.total_matches ?? 0, filters: payload.filters }
                  : t
              )
            );
          } else if (currentEvent === "candidates") {
            setCars(payload.items || []);
            setTurns((prev) =>
              prev.map((t) => (t.id === assistantId ? { ...t, candidates: payload.items || [] } : t))
            );
          } else if (currentEvent === "ambiguity") {
            setTurns((prev) =>
              prev.map((t) => (t.id === assistantId ? { ...t, ambiguity: payload.flags || [] } : t))
            );
          } else if (currentEvent === "questions") {
            setTurns((prev) =>
              prev.map((t) => (t.id === assistantId ? { ...t, questions: payload.items || [] } : t))
            );
          } else if (currentEvent === "delta") {
            setTurns((prev) =>
              prev.map((t) => (t.id === assistantId ? { ...t, content: t.content + (payload.text || "") } : t))
            );
          } else if (currentEvent === "suggestions") {
            setTurns((prev) =>
              prev.map((t) => (t.id === assistantId ? { ...t, suggestions: payload.items || [] } : t))
            );
          } else if (currentEvent === "compare" && payload.cars?.length >= 2) {
            setCompareRefs(payload.cars.map((c: CarCardType) => c.ref));
            setCompareOpen(true);
          }
        }
      }
    } catch (err) {
      if ((err as Error)?.name === "AbortError") {
        setTurns((prev) =>
          prev.map((t) =>
            t.id === assistantId
              ? { ...t, content: t.content ? `${t.content}\n\n*(Stopped)*` : "*(Stopped)*" }
              : t
          )
        );
      } else {
        setTurns((prev) =>
          prev.map((t) =>
            t.id === assistantId
              ? {
                  ...t,
                  content: t.content
                    ? `${t.content}\n\n*(Network error: ${String(err)})*`
                    : `Network error: ${String(err)}`,
                }
              : t
          )
        );
      }
    } finally {
      if (chatAbortRef.current === controller) {
        chatAbortRef.current = null;
      }
      setIsStreaming(false);
      setStatusText(null);
    }
  };

  const handleResolveAmbiguity = (flag: AmbiguityFlag, choice: "emi" | "lakh") => {
    if (choice === "emi") {
      const next: SearchFilters = {
        ...filters,
        max_price_inr: null,
        max_emi_inr: flag.emi_option.max_emi_inr,
      };
      applyManualFilters(next);
      sendMessage(`Show cars with EMI under ₹${flag.emi_option.max_emi_inr.toLocaleString("en-IN")}/month`, next);
    } else {
      const next: SearchFilters = {
        ...filters,
        max_emi_inr: null,
        max_price_inr: flag.lakh_option.max_price_inr,
      };
      applyManualFilters(next);
      sendMessage(`I meant price under ${formatInrShort(flag.lakh_option.max_price_inr)}`, next);
    }
  };

  const loadGarageCars = useCallback(
    async (refsOverride?: string[], sidOverride?: string | null) => {
      const activeRefs = refsOverride ?? shortlistRefs;
      const sid = sidOverride !== undefined ? sidOverride : sessionId;
      setLoadingGarage(true);
      try {
        if (sid) {
          const resp = await fetch(`/api/shortlist/${encodeURIComponent(sid)}`, { cache: "no-store" });
          if (resp.ok) {
            const d = (await resp.json()) as { refs: string[]; items: CarCardType[] };
            const serverRefs = Array.isArray(d.refs) ? d.refs : [];
            if (serverRefs.length > 0 || activeRefs.length === 0) {
              setShortlistRefs(serverRefs);
              setShortlistCars(Array.isArray(d.items) ? d.items : []);
              if (typeof window !== "undefined") {
                window.localStorage.setItem(SHORTLIST_STORAGE_KEY, JSON.stringify(serverRefs));
              }
              return;
            }
            const putResp = await fetch(`/api/shortlist/${encodeURIComponent(sid)}`, {
              method: "PUT",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ refs: activeRefs }),
            });
            if (putResp.ok) {
              const pd = (await putResp.json()) as { items: CarCardType[] };
              setShortlistCars(Array.isArray(pd.items) ? pd.items : []);
              return;
            }
          }
        }
        if (activeRefs.length === 0) {
          setShortlistCars([]);
          return;
        }
        // Chunk in groups of 4 to satisfy /api/compare max_length=4 without truncating the garage
        const chunks: string[][] = [];
        for (let i = 0; i < activeRefs.length; i += 4) {
          chunks.push(activeRefs.slice(i, i + 4));
        }
        const results = await Promise.all(
          chunks.map(async (chunk) => {
            const cmp = await fetch("/api/compare", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ refs: chunk }),
            });
            if (!cmp.ok) return [] as CarCardType[];
            const data = (await cmp.json()) as { cars: CarCardType[] };
            return Array.isArray(data.cars) ? data.cars : [];
          })
        );
        setShortlistCars(results.flat());
      } catch {
        // ignore garage errors
      } finally {
        setLoadingGarage(false);
      }
    },
    [sessionId, shortlistRefs]
  );

  const toggleSave = async (car: CarCardType) => {
    const alreadySaved = shortlistRefs.includes(car.ref);
    const nextRefs = alreadySaved
      ? shortlistRefs.filter((r) => r !== car.ref)
      : [car.ref, ...shortlistRefs].slice(0, 40);
    setShortlistRefs(nextRefs);
    if (alreadySaved) {
      setShortlistCars((prev) => prev.filter((c) => c.ref !== car.ref));
    } else {
      setShortlistCars((prev) => [car, ...prev.filter((c) => c.ref !== car.ref)]);
    }
    if (typeof window !== "undefined") {
      window.localStorage.setItem(SHORTLIST_STORAGE_KEY, JSON.stringify(nextRefs));
    }
    if (sessionId) {
      fetch(`/api/shortlist/${encodeURIComponent(sessionId)}/toggle`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ref: car.ref }),
      }).catch(() => {});
    }
  };

  const clearGarage = async () => {
    setShortlistRefs([]);
    setShortlistCars([]);
    if (typeof window !== "undefined") {
      window.localStorage.setItem(SHORTLIST_STORAGE_KEY, JSON.stringify([]));
    }
    if (sessionId) {
      fetch(`/api/shortlist/${encodeURIComponent(sessionId)}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ refs: [] }),
      }).catch(() => {});
    }
  };

  const toggleCompare = (car: CarCardType) => {
    setCompareRefs((prev) => {
      const next = prev.includes(car.ref)
        ? prev.filter((r) => r !== car.ref)
        : prev.length >= 4
          ? [...prev.slice(1), car.ref]
          : [...prev, car.ref];
      if (typeof window !== "undefined") {
        window.sessionStorage.setItem(COMPARE_STORAGE_KEY, JSON.stringify(next));
      }
      return next;
    });
  };

  const handleInspectCar = useCallback(
    (car: CarCardType) => {
      if (typeof window !== "undefined") {
        try {
          window.sessionStorage.setItem(
            `carvault_inspect_preview_${car.source}_${car.listing_id}`,
            JSON.stringify(car)
          );
          window.sessionStorage.setItem(COMPARE_STORAGE_KEY, JSON.stringify(compareRefs));
        } catch {
          // ignore storage errors
        }
      }
      router.push(`/cars/${encodeURIComponent(car.source)}/${encodeURIComponent(car.listing_id)}`);
    },
    [compareRefs, router]
  );

  const handleNewChat = () => {
    setSessionId(null);
    setTurns([]);
    if (typeof window !== "undefined") {
      window.localStorage.removeItem(HISTORY_STORAGE_KEY);
    }
    setFilters(EMPTY_FILTERS);
    setSearchDraft("");
    setPage(1);
    fetchCars(EMPTY_FILTERS, null, 1);
  };

  const handleLogout = async () => {
    await fetch("/api/auth/logout", { method: "POST" }).catch(() => {});
    router.replace("/login");
    router.refresh();
  };

  // Active filter pills
  const pills = useMemo(() => {
    const out: Array<{ label: string; clear: () => void }> = [];
    filters.makes.forEach((m) =>
      out.push({
        label: m,
        clear: () => applyManualFilters({ ...filters, makes: filters.makes.filter((x) => x !== m) }),
      })
    );
    filters.models.forEach((m) =>
      out.push({
        label: `Model: ${m}`,
        clear: () => applyManualFilters({ ...filters, models: filters.models.filter((x) => x !== m) }),
      })
    );
    filters.body_types.forEach((b) =>
      out.push({
        label: titleCase(b),
        clear: () => applyManualFilters({ ...filters, body_types: filters.body_types.filter((x) => x !== b) }),
      })
    );
    filters.fuels.forEach((f) =>
      out.push({
        label: titleCase(f),
        clear: () => applyManualFilters({ ...filters, fuels: filters.fuels.filter((x) => x !== f) }),
      })
    );
    filters.transmissions.forEach((t) =>
      out.push({
        label: titleCase(t),
        clear: () => applyManualFilters({ ...filters, transmissions: filters.transmissions.filter((x) => x !== t) }),
      })
    );
    filters.cities.forEach((c) =>
      out.push({
        label: titleCase(c),
        clear: () => applyManualFilters({ ...filters, cities: filters.cities.filter((x) => x !== c) }),
      })
    );
    filters.metros.forEach((m) =>
      out.push({
        label: m.toUpperCase(),
        clear: () => applyManualFilters({ ...filters, metros: filters.metros.filter((x) => x !== m) }),
      })
    );
    filters.dealer_types.forEach((d) =>
      out.push({
        label: d === "local" ? "Local Showrooms Only" : "National Hubs Only",
        clear: () => applyManualFilters({ ...filters, dealer_types: [] }),
      })
    );
    filters.sources.forEach((s) =>
      out.push({
        label: `Seller: ${s}`,
        clear: () => applyManualFilters({ ...filters, sources: filters.sources.filter((x) => x !== s) }),
      })
    );
    filters.rto_states.forEach((r) =>
      out.push({
        label: `RTO: ${r}`,
        clear: () => applyManualFilters({ ...filters, rto_states: filters.rto_states.filter((x) => x !== r) }),
      })
    );
    if (filters.min_price_inr !== null) {
      out.push({
        label: `≥ ${formatInrShort(filters.min_price_inr)}`,
        clear: () => applyManualFilters({ ...filters, min_price_inr: null }),
      });
    }
    if (filters.max_price_inr !== null) {
      out.push({
        label: `≤ ${formatInrShort(filters.max_price_inr)}`,
        clear: () => applyManualFilters({ ...filters, max_price_inr: null }),
      });
    }
    if (filters.max_emi_inr !== null) {
      out.push({
        label: `EMI ≤ ₹${filters.max_emi_inr.toLocaleString("en-IN")}/mo`,
        clear: () => applyManualFilters({ ...filters, max_emi_inr: null }),
      });
    }
    if (filters.min_year !== null) {
      out.push({
        label: `Year ≥ ${filters.min_year}`,
        clear: () => applyManualFilters({ ...filters, min_year: null }),
      });
    }
    if (filters.max_year !== null) {
      out.push({
        label: `Year ≤ ${filters.max_year}`,
        clear: () => applyManualFilters({ ...filters, max_year: null }),
      });
    }
    if (filters.max_kms !== null) {
      out.push({
        label: `≤ ${filters.max_kms.toLocaleString("en-IN")} km`,
        clear: () => applyManualFilters({ ...filters, max_kms: null }),
      });
    }
    if (filters.max_owners !== null) {
      out.push({
        label: `≤ ${filters.max_owners} Owner${filters.max_owners > 1 ? "s" : ""}`,
        clear: () => applyManualFilters({ ...filters, max_owners: null }),
      });
    }
    if (filters.min_efficiency !== null) {
      out.push({
        label: `Mileage ≥ ${filters.min_efficiency}`,
        clear: () => applyManualFilters({ ...filters, min_efficiency: null }),
      });
    }
    if (filters.certified_only) {
      out.push({
        label: "Certified Only",
        clear: () => applyManualFilters({ ...filters, certified_only: false }),
      });
    }
    if (filters.has_price_drop_only) {
      out.push({
        label: "Price Drops",
        clear: () => applyManualFilters({ ...filters, has_price_drop_only: false }),
      });
    }
    if (filters.great_deals_only) {
      out.push({
        label: "Great Deals",
        clear: () => applyManualFilters({ ...filters, great_deals_only: false }),
      });
    }
    if (filters.text_query) {
      out.push({
        label: `Search: "${filters.text_query}"`,
        clear: () => {
          setSearchDraft("");
          applyManualFilters({ ...filters, text_query: null });
        },
      });
    }
    return out;
  }, [filters, applyManualFilters]);

  const syncLabel = formatSyncTime(highlightsData?.stats.last_crawl_at);

  return (
    <div className="app-shell">
      {/* Responsive Top Navigation Bar */}
      <header className="top-header">
        <div className="header-brand-group">
          <BrandMark size={26} variant="lockup" />
          <span
            className="mono header-sync-pill"
            title={
              highlightsData?.stats.last_crawl_at
                ? `Last inventory crawl: ${highlightsData.stats.last_crawl_at} (${highlightsData.stats.db_engine})`
                : "PostgreSQL live inventory"
            }
          >
            {totalMatches.toLocaleString("en-IN")} cars · {syncLabel}
          </span>
        </div>

        {/* Desktop Navigation Actions (> 640px) */}
        <div className="header-actions-desktop">
          <button
            type="button"
            onClick={() => {
              setHighlightsOpen(true);
              fetchHighlights();
            }}
            style={{
              padding: "6px 11px",
              borderRadius: 8,
              border: "1px solid var(--border-strong)",
              background: "var(--surface)",
              color: "var(--ink)",
              fontSize: 12.5,
              fontWeight: 600,
              cursor: "pointer",
              display: "inline-flex",
              alignItems: "center",
              gap: 5,
              whiteSpace: "nowrap",
            }}
          >
            <Flame size={14} color="var(--green)" />
            Deals & Drops
            {highlightsData && highlightsData.stats.total_great_deals > 0 && (
              <span
                className="mono"
                style={{
                  background: "var(--green-soft)",
                  color: "var(--green)",
                  borderRadius: 999,
                  fontSize: 10.5,
                  padding: "0 6px",
                  lineHeight: "16px",
                }}
              >
                {highlightsData.stats.total_great_deals}
              </span>
            )}
          </button>
          <button
            type="button"
            onClick={() => {
              setGarageOpen(true);
              loadGarageCars();
            }}
            style={{
              padding: "6px 11px",
              borderRadius: 8,
              border: shortlistRefs.length > 0 ? "1px solid var(--accent)" : "1px solid var(--border-strong)",
              background: shortlistRefs.length > 0 ? "var(--accent-soft)" : "var(--surface)",
              color: shortlistRefs.length > 0 ? "var(--accent)" : "var(--ink)",
              fontSize: 12.5,
              fontWeight: 600,
              cursor: "pointer",
              display: "inline-flex",
              alignItems: "center",
              gap: 5,
              whiteSpace: "nowrap",
            }}
          >
            <Bookmark size={13} fill={shortlistRefs.length > 0 ? "currentColor" : "none"} />
            Garage ({shortlistRefs.length})
          </button>
          {compareRefs.length > 0 && (
            <button
              type="button"
              onClick={() => setCompareOpen(true)}
              style={{
                padding: "6px 11px",
                borderRadius: 8,
                border: "1px solid var(--accent)",
                background: "var(--accent-soft)",
                color: "var(--accent)",
                fontSize: 12.5,
                fontWeight: 700,
                cursor: "pointer",
                display: "inline-flex",
                alignItems: "center",
                gap: 5,
                whiteSpace: "nowrap",
              }}
            >
              <GitCompareArrows size={14} />
              Compare ({compareRefs.length})
            </button>
          )}
          <button
            type="button"
            onClick={handleOpenHistory}
            style={{
              padding: "6px 11px",
              borderRadius: 8,
              border: "1px solid var(--border-strong)",
              background: "transparent",
              color: "var(--ink-secondary)",
              fontSize: 12.5,
              fontWeight: 600,
              cursor: "pointer",
              display: "inline-flex",
              alignItems: "center",
              gap: 5,
              whiteSpace: "nowrap",
            }}
          >
            <History size={13} />
            History
          </button>
          <button
            type="button"
            onClick={() => setCatalogOpen(true)}
            style={{
              padding: "6px 12px",
              borderRadius: 8,
              border: "1px solid var(--border-strong)",
              background: "var(--surface)",
              color: "var(--ink)",
              fontSize: 12.5,
              fontWeight: 600,
              cursor: "pointer",
              display: "inline-flex",
              alignItems: "center",
              gap: 6,
              whiteSpace: "nowrap",
            }}
          >
            <LayoutGrid size={13} />
            Browse Catalog
            {pills.length > 0 && (
              <span
                className="mono"
                style={{
                  background: "var(--accent)",
                  color: "#fff",
                  borderRadius: 999,
                  fontSize: 10.5,
                  padding: "0 6px",
                  lineHeight: "16px",
                }}
              >
                {pills.length}
              </span>
            )}
          </button>
          {turns.length > 0 && (
            <button
              type="button"
              onClick={handleNewChat}
              style={{
                padding: "6px 11px",
                borderRadius: 8,
                border: "1px solid var(--border-strong)",
                background: "transparent",
                color: "var(--ink-secondary)",
                fontSize: 12.5,
                fontWeight: 600,
                cursor: "pointer",
                display: "inline-flex",
                alignItems: "center",
                gap: 5,
                whiteSpace: "nowrap",
              }}
            >
              <RotateCcw size={12} />
              New Chat
            </button>
          )}
          {authEnabled && (
            <button
              type="button"
              onClick={handleLogout}
              title="Lock showroom"
              aria-label="Lock showroom"
              style={{
                padding: "6px 9px",
                borderRadius: 8,
                border: "1px solid var(--border-strong)",
                background: "transparent",
                color: "var(--ink-secondary)",
                fontSize: 12,
                fontWeight: 600,
                cursor: "pointer",
                display: "inline-flex",
                alignItems: "center",
                gap: 4,
              }}
            >
              <LogOut size={13} />
            </button>
          )}
        </div>

        {/* Mobile Compact Actions (<= 640px) */}
        <div className="header-actions-mobile">
          {compareRefs.length > 0 && (
            <button
              type="button"
              onClick={() => setCompareOpen(true)}
              aria-label={`Compare ${compareRefs.length} pinned vehicles`}
              style={{
                padding: "6px 9px",
                borderRadius: 8,
                border: "1px solid var(--accent)",
                background: "var(--accent-soft)",
                color: "var(--accent)",
                fontSize: 12,
                fontWeight: 700,
                cursor: "pointer",
                display: "inline-flex",
                alignItems: "center",
                gap: 4,
                minHeight: 36,
              }}
            >
              <GitCompareArrows size={14} />
              <span className="mono">{compareRefs.length}</span>
            </button>
          )}
          <button
            type="button"
            className="icon-btn"
            onClick={() => setCatalogOpen(true)}
            aria-label="Browse Catalog"
            title="Browse Catalog"
            style={{ position: "relative" }}
          >
            <LayoutGrid size={16} />
            {pills.length > 0 && (
              <span
                className="mono"
                style={{
                  position: "absolute",
                  top: -4,
                  right: -4,
                  background: "var(--accent)",
                  color: "#fff",
                  borderRadius: 999,
                  fontSize: 10,
                  fontWeight: 700,
                  minWidth: 16,
                  height: 16,
                  padding: "0 4px",
                  display: "inline-flex",
                  alignItems: "center",
                  justifyContent: "center",
                }}
              >
                {pills.length}
              </span>
            )}
          </button>
          <button
            type="button"
            className="icon-btn"
            onClick={() => setMobileMenuOpen(true)}
            aria-label="Open menu"
            title="Menu"
          >
            <Menu size={17} />
          </button>
        </div>
      </header>

      {/* Mobile Action Sheet */}
      {mobileMenuOpen && (
        <div
          className="mobile-menu-backdrop"
          onClick={() => setMobileMenuOpen(false)}
          role="dialog"
          aria-modal="true"
          aria-label="Showroom navigation menu"
        >
          <div className="mobile-menu-sheet" onClick={(e) => e.stopPropagation()}>
            <div
              style={{
                display: "flex",
                alignItems: "center",
                justifyContent: "space-between",
                paddingBottom: 8,
                borderBottom: "1px solid var(--border)",
              }}
            >
              <div>
                <div style={{ fontSize: 14.5, fontWeight: 700 }}>CarVault Showroom</div>
                <div className="mono" style={{ fontSize: 11.5, color: "var(--ink-secondary)" }}>
                  {totalMatches.toLocaleString("en-IN")} cars · {syncLabel}
                </div>
              </div>
              <button
                type="button"
                className="icon-btn"
                onClick={() => setMobileMenuOpen(false)}
                aria-label="Close menu"
              >
                <X size={16} />
              </button>
            </div>

            <button
              type="button"
              onClick={() => {
                setMobileMenuOpen(false);
                setHighlightsOpen(true);
                fetchHighlights();
              }}
              style={{
                padding: "11px 12px",
                borderRadius: 10,
                border: "1px solid var(--border)",
                background: "var(--bg)",
                color: "var(--ink)",
                fontSize: 14,
                fontWeight: 600,
                cursor: "pointer",
                display: "flex",
                alignItems: "center",
                justifyContent: "space-between",
              }}
            >
              <span style={{ display: "inline-flex", alignItems: "center", gap: 8 }}>
                <Flame size={16} color="var(--green)" />
                Deals & Drops
              </span>
              {highlightsData && highlightsData.stats.total_great_deals > 0 && (
                <span
                  className="mono"
                  style={{
                    background: "var(--green-soft)",
                    color: "var(--green)",
                    borderRadius: 999,
                    fontSize: 11.5,
                    padding: "2px 8px",
                  }}
                >
                  {highlightsData.stats.total_great_deals}
                </span>
              )}
            </button>

            <button
              type="button"
              onClick={() => {
                setMobileMenuOpen(false);
                setGarageOpen(true);
                loadGarageCars();
              }}
              style={{
                padding: "11px 12px",
                borderRadius: 10,
                border: shortlistRefs.length > 0 ? "1px solid var(--accent)" : "1px solid var(--border)",
                background: shortlistRefs.length > 0 ? "var(--accent-soft)" : "var(--bg)",
                color: shortlistRefs.length > 0 ? "var(--accent)" : "var(--ink)",
                fontSize: 14,
                fontWeight: 600,
                cursor: "pointer",
                display: "flex",
                alignItems: "center",
                justifyContent: "space-between",
              }}
            >
              <span style={{ display: "inline-flex", alignItems: "center", gap: 8 }}>
                <Bookmark size={16} fill={shortlistRefs.length > 0 ? "currentColor" : "none"} />
                Saved Garage
              </span>
              <span className="mono" style={{ fontSize: 12.5 }}>
                {shortlistRefs.length}
              </span>
            </button>

            <button
              type="button"
              onClick={() => {
                setMobileMenuOpen(false);
                handleOpenHistory();
              }}
              style={{
                padding: "11px 12px",
                borderRadius: 10,
                border: "1px solid var(--border)",
                background: "var(--bg)",
                color: "var(--ink)",
                fontSize: 14,
                fontWeight: 600,
                cursor: "pointer",
                display: "flex",
                alignItems: "center",
                gap: 8,
              }}
            >
              <History size={16} color="var(--ink-secondary)" />
              Chat History
            </button>

            <button
              type="button"
              onClick={() => {
                setMobileMenuOpen(false);
                setCatalogOpen(true);
              }}
              style={{
                padding: "11px 12px",
                borderRadius: 10,
                border: "1px solid var(--border)",
                background: "var(--bg)",
                color: "var(--ink)",
                fontSize: 14,
                fontWeight: 600,
                cursor: "pointer",
                display: "flex",
                alignItems: "center",
                justifyContent: "space-between",
              }}
            >
              <span style={{ display: "inline-flex", alignItems: "center", gap: 8 }}>
                <LayoutGrid size={16} />
                Browse Catalog
              </span>
              {pills.length > 0 && (
                <span
                  className="mono"
                  style={{
                    background: "var(--accent)",
                    color: "#fff",
                    borderRadius: 999,
                    fontSize: 11.5,
                    padding: "2px 8px",
                  }}
                >
                  {pills.length} active
                </span>
              )}
            </button>

            {turns.length > 0 && (
              <button
                type="button"
                onClick={() => {
                  setMobileMenuOpen(false);
                  handleNewChat();
                }}
                style={{
                  padding: "11px 12px",
                  borderRadius: 10,
                  border: "1px solid var(--border)",
                  background: "var(--bg)",
                  color: "var(--ink)",
                  fontSize: 14,
                  fontWeight: 600,
                  cursor: "pointer",
                  display: "flex",
                  alignItems: "center",
                  gap: 8,
                }}
              >
                <RotateCcw size={16} color="var(--ink-secondary)" />
                New Chat
              </button>
            )}

            {authEnabled && (
              <button
                type="button"
                onClick={() => {
                  setMobileMenuOpen(false);
                  handleLogout();
                }}
                style={{
                  padding: "11px 12px",
                  borderRadius: 10,
                  border: "1px solid var(--border)",
                  background: "var(--bg)",
                  color: "var(--ink-secondary)",
                  fontSize: 14,
                  fontWeight: 600,
                  cursor: "pointer",
                  display: "flex",
                  alignItems: "center",
                  gap: 8,
                }}
              >
                <LogOut size={16} />
                Lock Showroom
              </button>
            )}
          </div>
        </div>
      )}

      {/* Primary Chatbot-First Stage */}
      <AdvisorRail
        turns={turns}
        isStreaming={isStreaming}
        statusText={statusText}
        compareRefs={compareRefs}
        savedRefs={shortlistRefs}
        activeFilterCount={pills.length}
        totalCatalogMatches={totalMatches}
        onSend={(msg) => sendMessage(msg)}
        onStop={stopStreaming}
        onResolveAmbiguity={handleResolveAmbiguity}
        onInspectCar={handleInspectCar}
        onToggleCompare={toggleCompare}
        onToggleSave={toggleSave}
        onOpenCatalog={(turnFilters) => {
          if (turnFilters) {
            applyManualFilters({ ...EMPTY_FILTERS, ...turnFilters }, 1);
          }
          setCatalogOpen(true);
        }}
      />

      {/* Slide-Over Drawers */}
      <MemoCatalogDrawer
        open={catalogOpen}
        onClose={() => setCatalogOpen(false)}
        cars={cars}
        totalMatches={totalMatches}
        facets={facets}
        loadingGrid={loadingGrid}
        filters={filters}
        searchDraft={searchDraft}
        onSearchDraftChange={setSearchDraft}
        pills={pills}
        page={page}
        pageSize={PAGE_SIZE}
        hasChatTurns={turns.length > 0}
        compareRefs={compareRefs}
        shortlistRefs={shortlistRefs}
        onApplyFilters={applyManualFilters}
        onChangePage={changePage}
        onToggleCompare={toggleCompare}
        onToggleSave={toggleSave}
        onInspectCar={handleInspectCar}
      />

      <MemoHistoryDrawer
        open={historyOpen}
        onClose={() => setHistoryOpen(false)}
        items={historyItems}
        loading={loadingHistory}
        activeSessionId={sessionId}
        onSelectSession={async (sid) => {
          await loadHistoryThread(sid);
          setHistoryOpen(false);
        }}
        onDeleteSession={handleDeleteHistory}
      />

      <MemoGarageDrawer
        open={garageOpen}
        onClose={() => setGarageOpen(false)}
        shortlistRefs={shortlistRefs}
        shortlistCars={shortlistCars}
        loading={loadingGarage}
        compareRefs={compareRefs}
        onCompareTop={() => {
          const picked = shortlistRefs.slice(0, 4);
          setCompareRefs(picked);
          if (typeof window !== "undefined") {
            window.sessionStorage.setItem(COMPARE_STORAGE_KEY, JSON.stringify(picked));
          }
          setGarageOpen(false);
          setCompareOpen(true);
        }}
        onAskAdvisor={() => {
          setGarageOpen(false);
          sendMessage(
            `Compare and rank the vehicles in my Saved Garage (${shortlistRefs.slice(0, 6).join(", ")}), calling out which is the best deal and why.`
          );
        }}
        onClear={clearGarage}
        onToggleCompare={toggleCompare}
        onToggleSave={toggleSave}
        onInspectCar={handleInspectCar}
      />

      <MemoHighlightsDrawer
        open={highlightsOpen}
        onClose={() => setHighlightsOpen(false)}
        tab={highlightsTab}
        onTabChange={setHighlightsTab}
        data={highlightsData}
        loading={loadingHighlights}
        syncLabel={syncLabel}
        compareRefs={compareRefs}
        shortlistRefs={shortlistRefs}
        onOpenFilteredCatalog={() => {
          setHighlightsOpen(false);
          applyManualFilters(
            {
              ...EMPTY_FILTERS,
              has_price_drop_only: highlightsTab === "drops",
              great_deals_only: highlightsTab === "deals",
              sort_by:
                highlightsTab === "drops"
                  ? "savings_desc"
                  : highlightsTab === "deals"
                    ? "deal_desc"
                    : "relevance",
            },
            1
          );
          setCatalogOpen(true);
        }}
        onToggleCompare={toggleCompare}
        onToggleSave={toggleSave}
        onInspectCar={handleInspectCar}
      />

      {/* Modals */}
      <MemoCompareModal refs={compareRefs} open={compareOpen} onClose={() => setCompareOpen(false)} />
    </div>
  );
}
