import { useEffect, useRef, useState } from "react";
import {
  LogOut,
  MessageSquare,
  Plus,
  Receipt,
  SlidersHorizontal,
  UtensilsCrossed,
  X,
} from "lucide-react";
import { formatAllergenLabel, type Profile } from "../types";
import DietMark from "./DietMark";

export type AppView = "chat" | "explore" | "orders" | "preferences";

interface SidebarProps {
  activeView: AppView;
  onSelectView: (view: AppView) => void;
  onNewConversation: () => void;
  hasMessages: boolean;
  orderCount: number;
  profile: Profile;
  userLabel: string | null;
  health: "checking" | "ok" | "error";
  healthDetail: string;
  onSignOut: () => void;
  mobileOpen: boolean;
  onCloseMobile: () => void;
}

export default function Sidebar({
  activeView,
  onSelectView,
  onNewConversation,
  hasMessages,
  orderCount,
  profile,
  userLabel,
  health,
  healthDetail,
  onSignOut,
  mobileOpen,
  onCloseMobile,
}: SidebarProps) {
  const [confirmNewChat, setConfirmNewChat] = useState(false);
  const [confirmDemoExit, setConfirmDemoExit] = useState(false);
  const closeBtnRef = useRef<HTMLButtonElement | null>(null);

  useEffect(() => {
    if (!mobileOpen) return;
    const prev = document.activeElement as HTMLElement | null;
    closeBtnRef.current?.focus();
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") {
        e.preventDefault();
        onCloseMobile();
      }
    }
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
      prev?.focus();
    };
  }, [mobileOpen, onCloseMobile]);

  function go(view: AppView) {
    onSelectView(view);
    onCloseMobile();
  }

  return (
    <>
      {mobileOpen && (
        <div
          className="sidebar-backdrop"
          onClick={onCloseMobile}
          aria-hidden="true"
        />
      )}
      <aside
        className={`tg-sidebar ${mobileOpen ? "tg-sidebar-open" : ""}`}
        aria-label="Primary navigation"
      >
        <div className="sidebar-top">
          <button
            type="button"
            className="sidebar-brand"
            onClick={() => go("chat")}
            aria-label="Twiggy Genie home"
          >
            <span className="wordmark-main">
              twiggy<span className="wordmark-light">genie</span>
              <span className="wordmark-dot" aria-hidden="true" />
            </span>
            <span className="sidebar-tagline">AI food companion · MCP</span>
          </button>

          <button
            ref={closeBtnRef}
            type="button"
            className="btn-icon sidebar-mobile-close"
            onClick={onCloseMobile}
            aria-label="Close navigation menu"
          >
            <X size={18} strokeWidth={1.8} />
          </button>
        </div>

        <div className="sidebar-cta-wrap">
          {confirmNewChat ? (
            <div className="sidebar-confirm-row" role="group" aria-label="Confirm starting new conversation">
              <button
                type="button"
                className="btn btn-danger btn-sm"
                onClick={() => {
                  setConfirmNewChat(false);
                  onNewConversation();
                  go("chat");
                }}
              >
                Clear &amp; new
              </button>
              <button
                type="button"
                className="btn btn-ghost btn-sm"
                onClick={() => setConfirmNewChat(false)}
              >
                Keep
              </button>
            </div>
          ) : (
            <button
              type="button"
              className="btn-new-chat"
              onClick={() => {
                if (hasMessages) {
                  setConfirmNewChat(true);
                } else {
                  go("chat");
                }
              }}
            >
              <Plus size={16} strokeWidth={2} aria-hidden="true" />
              <span>New conversation</span>
            </button>
          )}
        </div>

        <nav className="sidebar-nav" aria-label="Workspace sections">
          <button
            type="button"
            className={`nav-item ${activeView === "chat" ? "nav-item-active" : ""}`}
            aria-current={activeView === "chat" ? "page" : undefined}
            onClick={() => go("chat")}
          >
            <MessageSquare size={17} strokeWidth={1.75} aria-hidden="true" />
            <span>Chat</span>
          </button>

          <button
            type="button"
            className={`nav-item ${activeView === "explore" ? "nav-item-active" : ""}`}
            aria-current={activeView === "explore" ? "page" : undefined}
            onClick={() => go("explore")}
          >
            <UtensilsCrossed size={17} strokeWidth={1.75} aria-hidden="true" />
            <span>Explore</span>
          </button>

          <button
            type="button"
            className={`nav-item ${activeView === "orders" ? "nav-item-active" : ""}`}
            aria-current={activeView === "orders" ? "page" : undefined}
            onClick={() => go("orders")}
          >
            <Receipt size={17} strokeWidth={1.75} aria-hidden="true" />
            <span>Orders</span>
            {orderCount > 0 && <span className="nav-count">{orderCount}</span>}
          </button>
        </nav>

        <div className="sidebar-footer">
          <div className="sidebar-profile-card">
            <div className="sidebar-profile-head">
              <DietMark vegType={profile.diet} size={13} />
              <span className="sidebar-city">{profile.city}</span>
              <span className="sidebar-diet-label">{profile.diet}</span>
              <button
                type="button"
                className={`sidebar-prefs-btn ${activeView === "preferences" ? "is-active" : ""}`}
                onClick={() => go("preferences")}
                aria-label="Saved preferences"
                aria-current={activeView === "preferences" ? "page" : undefined}
                title="Saved preferences"
              >
                <SlidersHorizontal size={14} strokeWidth={1.85} aria-hidden="true" />
              </button>
            </div>
            <div className="sidebar-profile-meta">
              {profile.allergens.length > 0
                ? `Blocks: ${profile.allergens.map(formatAllergenLabel).join(", ")}`
                : "No allergens excluded"}
            </div>
            {userLabel && userLabel !== "Quick Demo" && (
              <div className="sidebar-user-email" title={userLabel}>
                {userLabel}
              </div>
            )}
          </div>

          <div className="sidebar-status-row">
            <span
              className={`sidebar-health ${health === "error" ? "health-err" : health === "checking" ? "health-warn" : ""}`}
              role="status"
              aria-live="polite"
            >
              <span className="sidebar-health-dot" aria-hidden="true" />
              {healthDetail}
            </span>

            {userLabel === "Quick Demo" && confirmDemoExit ? (
              <div className="inline-confirm" role="group" aria-label="Confirm leaving demo">
                <button
                  type="button"
                  className="sidebar-text-btn danger"
                  onClick={() => {
                    setConfirmDemoExit(false);
                    onSignOut();
                  }}
                >
                  Leave
                </button>
                <button
                  type="button"
                  className="sidebar-text-btn"
                  onClick={() => setConfirmDemoExit(false)}
                >
                  Stay
                </button>
              </div>
            ) : (
              <button
                type="button"
                className="sidebar-text-btn"
                onClick={() => {
                  if (userLabel === "Quick Demo") {
                    setConfirmDemoExit(true);
                  } else {
                    onSignOut();
                  }
                }}
              >
                Sign out
                <LogOut size={12} strokeWidth={2} style={{ marginLeft: 4, verticalAlign: "-2px" }} aria-hidden="true" />
              </button>
            )}
          </div>
        </div>
      </aside>
    </>
  );
}
