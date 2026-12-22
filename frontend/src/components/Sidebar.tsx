import { useState } from "react";
import type { Profile } from "../types";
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
            type="button"
            className="btn-icon sidebar-mobile-close"
            onClick={onCloseMobile}
            aria-label="Close navigation menu"
          >
            ✕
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
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" aria-hidden="true">
                <path d="M12 5v14M5 12h14" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
              </svg>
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
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true">
              <path d="M4 12a8 8 0 0 1 16 0c0 4.4-3.6 8-8 8a8 8 0 0 1-3.6-.85L4 20l1.1-3.8A7.9 7.9 0 0 1 4 12Z" stroke="currentColor" strokeWidth="1.7" strokeLinejoin="round" />
            </svg>
            <span>Genie chat</span>
          </button>

          <button
            type="button"
            className={`nav-item ${activeView === "explore" ? "nav-item-active" : ""}`}
            aria-current={activeView === "explore" ? "page" : undefined}
            onClick={() => go("explore")}
          >
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true">
              <path d="M4 13h16a8 8 0 0 1-16 0Z" stroke="currentColor" strokeWidth="1.7" strokeLinejoin="round" />
              <path d="M9 7c0 1.4-1 2.1-1 3.2M14.5 5.5c0 1.7-1 2.4-1 3.7" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" />
            </svg>
            <span>Explore restaurants</span>
          </button>

          <button
            type="button"
            className={`nav-item ${activeView === "orders" ? "nav-item-active" : ""}`}
            aria-current={activeView === "orders" ? "page" : undefined}
            onClick={() => go("orders")}
          >
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true">
              <path d="M6 4h12v16l-2.5-1.5L13 20l-2.5-1.5L8 20l-2-1.5V4Z" stroke="currentColor" strokeWidth="1.7" strokeLinejoin="round" />
              <path d="M9 9h6M9 13h4" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" />
            </svg>
            <span>Your orders</span>
            {orderCount > 0 && <span className="nav-count">{orderCount}</span>}
          </button>

          <button
            type="button"
            className={`nav-item ${activeView === "preferences" ? "nav-item-active" : ""}`}
            aria-current={activeView === "preferences" ? "page" : undefined}
            onClick={() => go("preferences")}
          >
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true">
              <circle cx="12" cy="8" r="3.5" stroke="currentColor" strokeWidth="1.7" />
              <path d="M5 20a7 7 0 0 1 14 0" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" />
            </svg>
            <span>Saved preferences</span>
          </button>
        </nav>

        <div className="sidebar-footer">
          <div className="sidebar-profile-card">
            <div className="sidebar-profile-head">
              <DietMark vegType={profile.diet === "jain" ? "veg" : profile.diet} size={13} />
              <span className="sidebar-city">{profile.city}</span>
              <span className="sidebar-diet-label">{profile.diet}</span>
            </div>
            <div className="sidebar-profile-meta">
              {profile.allergens.length > 0
                ? `Blocks: ${profile.allergens.join(", ")}`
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
              </button>
            )}
          </div>
        </div>
      </aside>
    </>
  );
}
