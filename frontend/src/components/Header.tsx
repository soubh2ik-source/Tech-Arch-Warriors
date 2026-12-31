"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { 
  LungIcon, 
  ScanIcon, 
  ActivityIcon,
  SettingsIcon,
  CheckIcon, 
  ChevronDownIcon,
  ProbabilityBarsIcon
} from "@/components/Icons";
import { checkBackendHealth } from "@/lib/inferenceClient";
import { ClinicianUser } from "@/types/medical";

interface HeaderProps {
  user: ClinicianUser;
  onOpenAuth: () => void;
}

export const Header: React.FC<HeaderProps> = ({ 
  user, 
  onOpenAuth
}) => {
  const pathname = usePathname();
  const [isPythonOnline, setIsPythonOnline] = useState(false);

  useEffect(() => {
    let isMounted = true;
    async function checkHealth() {
      try {
        const health = await checkBackendHealth();
        if (isMounted) {
          setIsPythonOnline(health.online && health.ready);
        }
      } catch {
        if (isMounted) setIsPythonOnline(false);
      }
    }
    checkHealth();
    const interval = setInterval(checkHealth, 5000);
    return () => {
      isMounted = false;
      clearInterval(interval);
    };
  }, []);

  return (
    <header className="app-header">
      <div className="header-left">

        <Link href="/" className="brand-badge">
          <div className="brand-icon-box">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img 
              src="/logo.png" 
              alt="PulmoAI Logo" 
              className="brand-logo-img"
            />
          </div>
          <div className="brand-info">
            <span className="brand-name">
              PulmoAI
            </span>
            <span className="brand-sub">Chest CT Lung Check</span>
          </div>
        </Link>

        <nav className="header-nav">
          <Link 
            href="/" 
            className={`nav-tab-link ${pathname === "/" ? "active" : ""}`}
          >
            <ScanIcon size={16} />
            <span>Overview</span>
          </Link>

          <Link 
            href="/analysis" 
            className={`nav-tab-link ${pathname === "/analysis" ? "active" : ""}`}
          >
            <ActivityIcon size={16} />
            <span>Check a Scan</span>
          </Link>

          <Link 
            href="/#benchmarks" 
            className="nav-tab-link"
          >
            <ProbabilityBarsIcon size={16} />
            <span>Test Results</span>
          </Link>
        </nav>
      </div>

      <div className="header-right">
        <div 
          className={`system-status-indicator ${isPythonOnline ? "online" : ""}`}
          title={isPythonOnline ? "Main scan-checking service is connected" : "Main scan service is offline — backup checker is on"}
        >
          {isPythonOnline ? <CheckIcon size={14} /> : <ActivityIcon size={14} />}
          <span>{isPythonOnline ? "SCAN SERVICE READY" : "BACKUP MODE"}</span>
        </div>

        <button 
          className="clinician-profile-btn" 
          onClick={onOpenAuth}
          title="Open doctor profile"
        >
          <div className="avatar-initials">SM</div>
          <div className="clinician-text">
            <span className="clinician-name">{user.name}</span>
            <span className="clinician-role">{user.licenseId}</span>
          </div>
          <ChevronDownIcon size={14} />
        </button>
      </div>
    </header>
  );
};
