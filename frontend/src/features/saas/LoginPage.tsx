import { useEffect, useRef, useState } from 'react';
import axios from 'axios';
import { Link, Navigate, useLocation, useNavigate } from 'react-router-dom';
import { AlertCircle, ArrowRight, Check, Eye, EyeOff, Lock, Mail } from 'lucide-react';
import { useSaasSession } from '@/hooks/useSaasSession';
import { saasService } from '@/services/saasService';

interface Snowflake {
  x: number;
  y: number;
  z: number;
  r: number;
  speedY: number;
  speedX: number;
  opacity: number;
}

export function LoginPage() {
  const navigate = useNavigate();
  const location = useLocation();
  const { user, isSaasToken, applyAuthSession } = useSaasSession();
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [rememberMe, setRememberMe] = useState(false);
  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    let animId = 0;
    const resize = () => {
      canvas.width = window.innerWidth;
      canvas.height = window.innerHeight;
    };
    resize();
    window.addEventListener('resize', resize);

    const flakes: Snowflake[] = Array.from({ length: 110 }, () => {
      const z = Math.random();
      return {
        x: Math.random() * canvas.width,
        y: Math.random() * canvas.height,
        z,
        r: 1 + z * 3.2,
        speedY: 0.4 + z * 1.6,
        speedX: (Math.random() - 0.5) * (0.3 + z * 0.5),
        opacity: 0.2 + z * 0.65,
      };
    });

    const render = () => {
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      for (const f of flakes) {
        f.y += f.speedY;
        f.x += f.speedX;
        if (f.y > canvas.height + 10) {
          f.y = -10;
          f.x = Math.random() * canvas.width;
        }
        if (f.x > canvas.width + 10) f.x = -10;
        if (f.x < -10) f.x = canvas.width + 10;

        ctx.beginPath();
        ctx.arc(f.x, f.y, f.r, 0, Math.PI * 2);
        ctx.fillStyle = `rgba(235, 244, 248, ${f.opacity})`;
        ctx.fill();
      }
      animId = requestAnimationFrame(render);
    };
    animId = requestAnimationFrame(render);

    return () => {
      cancelAnimationFrame(animId);
      window.removeEventListener('resize', resize);
    };
  }, []);

  const from = (location.state as { from?: { pathname?: string; search?: string } } | null)?.from;
  const redirectTo =
    from?.pathname && from.pathname !== '/login' ? `${from.pathname}${from.search ?? ''}` : '/';

  if (isSaasToken && user) {
    return <Navigate to={redirectTo} replace />;
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!email.trim() || !password) return;
    setLoading(true);
    setErrorMsg(null);
    try {
      const res = await saasService.login({ email: email.trim(), password });
      applyAuthSession(res);
      navigate(redirectTo, { replace: true });
    } catch (err) {
      if (axios.isAxiosError(err)) {
        const msg =
          (err.response?.data as { error?: { message?: string }; detail?: string } | undefined)
            ?.error?.message ??
          (err.response?.data as { detail?: string } | undefined)?.detail ??
          'Invalid email or password.';
        setErrorMsg(msg);
      } else {
        setErrorMsg('Unable to sign in. Please try again.');
      }
    } finally {
      setLoading(false);
    }
  }

  const emailValid = email.includes('@') && email.includes('.');

  return (
    <div
      className="relative flex min-h-screen w-full flex-col items-center justify-center overflow-hidden px-4 py-10"
      style={{
        background: 'radial-gradient(circle at 30% 25%, #1E2C33 0%, #121B20 55%, #0A1014 100%)',
      }}
    >
      <canvas
        ref={canvasRef}
        className="pointer-events-none absolute inset-0 h-full w-full"
        aria-hidden="true"
      />

      <div className="relative z-10 w-full max-w-[420px] rounded-2xl border border-white/15 bg-white p-8 shadow-2xl sm:p-10">
        {/* USEReady Logo */}
        <div className="mb-5 flex justify-center">
          <img
            src="/useready-logo.png"
            alt="USEReady"
            className="h-11 w-auto object-contain"
          />
        </div>

        <div className="mb-6 text-center">
          <h1 className="text-2xl font-bold tracking-tight text-[#172B26]">Welcome Back</h1>
          <p className="mt-1 text-xs font-medium text-[#4B5853]">
            USEReady AI Gateway Control Plane
          </p>
          <p className="mt-0.5 text-xs text-[#68756F]">Sign in to access your dashboard</p>
        </div>

        {errorMsg && (
          <div className="mb-4 flex items-center gap-2 rounded-lg border border-red-200 bg-red-50 px-3.5 py-2.5 text-xs text-red-800">
            <AlertCircle className="h-4 w-4 shrink-0 text-red-600" />
            <span>{errorMsg}</span>
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-3.5">
          {/* Email */}
          <div className="relative">
            <Mail className="pointer-events-none absolute left-3.5 top-3 h-4 w-4 text-[#68756F]" />
            <input
              type="email"
              required
              autoComplete="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="Enter your email address"
              className="w-full rounded-lg border border-[#E5EBE7] bg-[#F8FAF9] py-2.5 pl-10 pr-9 text-sm text-[#172B26] placeholder-[#68756F] focus:border-[#16835D] focus:bg-white focus:outline-none"
            />
            {emailValid && (
              <Check className="pointer-events-none absolute right-3 top-3 h-4 w-4 text-[#16835D]" />
            )}
          </div>

          {/* Password */}
          <div className="relative">
            <Lock className="pointer-events-none absolute left-3.5 top-3 h-4 w-4 text-[#68756F]" />
            <input
              type={showPassword ? 'text' : 'password'}
              required
              autoComplete="current-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="Password"
              className="w-full rounded-lg border border-[#E5EBE7] bg-[#F8FAF9] py-2.5 pl-10 pr-10 text-sm text-[#172B26] placeholder-[#68756F] focus:border-[#16835D] focus:bg-white focus:outline-none"
            />
            <button
              type="button"
              onClick={() => setShowPassword(!showPassword)}
              className="absolute right-3 top-3 text-[#68756F] hover:text-[#172B26]"
              aria-label={showPassword ? 'Hide password' : 'Show password'}
            >
              {showPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
            </button>
          </div>

          <div className="flex items-center justify-between pt-0.5 text-xs">
            <label className="flex cursor-pointer items-center gap-2 text-[#4B5853]">
              <input
                type="checkbox"
                checked={rememberMe}
                onChange={(e) => setRememberMe(e.target.checked)}
                className="h-3.5 w-3.5 rounded border-[#E5EBE7] text-[#16835D]"
              />
              Remember me
            </label>
            <Link to="/forgot-password" className="font-medium text-[#16835D] hover:underline">
              Forgot Password?
            </Link>
          </div>

          <button
            type="submit"
            disabled={loading}
            className="mt-1 flex w-full items-center justify-center gap-2 rounded-lg bg-[#16835D] py-2.5 text-xs font-semibold uppercase tracking-wider text-white shadow-sm transition-colors hover:bg-[#105D45] disabled:opacity-60"
          >
            {loading ? 'Signing in...' : 'LOG IN'}
            <ArrowRight className="h-4 w-4" />
          </button>
        </form>

        {/* OR CONTINUE WITH */}
        <div className="my-5 flex items-center gap-3">
          <div className="h-px flex-1 bg-[#E5EBE7]" />
          <span className="text-[11px] font-medium uppercase tracking-wider text-[#68756F]">
            OR CONTINUE WITH
          </span>
          <div className="h-px flex-1 bg-[#E5EBE7]" />
        </div>

        <div className="flex items-center justify-center gap-4">
          {/* Google */}
          <button
            type="button"
            onClick={() => setErrorMsg('Google SSO is not configured in this environment.')}
            title="Continue with Google"
            className="flex h-10 w-10 items-center justify-center rounded-full border border-[#E5EBE7] bg-white shadow-xs transition-colors hover:bg-[#F8FAF9]"
          >
            <svg className="h-5 w-5" viewBox="0 0 24 24">
              <path fill="#4285F4" d="M22.56 12.25c0-.78-.07-1.53-.2-2.25H12v4.26h5.92c-.26 1.37-1.04 2.53-2.21 3.31v2.77h3.57c2.08-1.92 3.28-4.74 3.28-8.09z" />
              <path fill="#34A853" d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.57-2.77c-.98.66-2.23 1.06-3.71 1.06-2.86 0-5.29-1.93-6.16-4.53H2.18v2.84C3.99 20.53 7.7 23 12 23z" />
              <path fill="#FBBC05" d="M5.84 14.09c-.22-.66-.35-1.36-.35-2.09s.13-1.43.35-2.09V7.07H2.18C1.43 8.55 1 10.22 1 12s.43 3.45 1.18 4.93l2.85-2.22.81-.62z" />
              <path fill="#EA4335" d="M12 5.38c1.62 0 3.06.56 4.21 1.64l3.15-3.15C17.45 2.09 14.97 1 12 1 7.7 1 3.99 3.47 2.18 7.07l3.66 2.84c.87-2.6 3.3-4.53 6.16-4.53z" />
            </svg>
          </button>

          {/* Microsoft */}
          <button
            type="button"
            onClick={() => setErrorMsg('Microsoft SSO is not configured in this environment.')}
            title="Continue with Microsoft"
            className="flex h-10 w-10 items-center justify-center rounded-full border border-[#E5EBE7] bg-white shadow-xs transition-colors hover:bg-[#F8FAF9]"
          >
            <svg className="h-4 w-4" viewBox="0 0 21 21">
              <rect x="1" y="1" width="9" height="9" fill="#F25022" />
              <rect x="11" y="1" width="9" height="9" fill="#7FBA00" />
              <rect x="1" y="11" width="9" height="9" fill="#00A4EF" />
              <rect x="11" y="11" width="9" height="9" fill="#FFB900" />
            </svg>
          </button>

          {/* LinkedIn */}
          <button
            type="button"
            onClick={() => setErrorMsg('LinkedIn SSO is not configured in this environment.')}
            title="Continue with LinkedIn"
            className="flex h-10 w-10 items-center justify-center rounded-full border border-[#E5EBE7] bg-white shadow-xs transition-colors hover:bg-[#F8FAF9]"
          >
            <svg className="h-4 w-4" viewBox="0 0 24 24" fill="#0A66C2">
              <path d="M19 3a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h14m-.5 15.5v-5.3a3.26 3.26 0 0 0-3.26-3.26c-.85 0-1.84.52-2.28 1.3v-1.11h-2.79v8.37h2.79v-4.93c0-.77.62-1.4 1.39-1.4a1.4 1.4 0 0 1 1.4 1.4v4.93h2.75M6.88 8.56a1.68 1.68 0 0 0 1.68-1.68c0-.93-.75-1.69-1.68-1.69a1.69 1.69 0 0 0-1.69 1.69c0 .93.76 1.68 1.69 1.68m1.39 9.94v-8.37H5.5v8.37h2.77z" />
            </svg>
          </button>
        </div>

        <p className="mt-6 text-center text-xs text-[#68756F]">
          Don&apos;t have an account?{' '}
          <Link to="/register" className="font-semibold text-[#16835D] hover:underline">
            Sign Up
          </Link>
        </p>
      </div>
    </div>
  );
}
