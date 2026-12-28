/**
 * FixNow - Client-to-Backend MongoDB API Bridge (api.js)
 * Synchronizes client transactions directly with FastAPI + MongoDB.
 * Provides transparent fallback to browser storage if backend is offline.
 */

(function () {
  'use strict';

  const isHttpHosted = typeof window !== 'undefined' &&
    window.location &&
    (window.location.protocol === 'http:' || window.location.protocol === 'https:') &&
    window.location.hostname !== '';

  const originBase = (isHttpHosted && window.location.port !== '5500' && window.location.port !== '3000' && window.location.port !== '8080')
    ? window.location.origin
    : 'http://localhost:8000';

  const API_BASE = `${originBase}/api/v1`;
  const HEALTH_URL = `${originBase}/api/v1/health`;
  let isBackendOnline = false;

  // Probe backend status on startup
  async function checkBackendHealth() {
    try {
      const fetchOpts = { method: 'GET' };
      if (typeof AbortSignal !== 'undefined' && typeof AbortSignal.timeout === 'function') {
        fetchOpts.signal = AbortSignal.timeout(4000);
      }
      const res = await fetch(HEALTH_URL, fetchOpts);
      if (res.ok) {
        const data = await res.json();
        if (data && data.app && data.app.indexOf('FixNow') !== -1) {
          isBackendOnline = true;
          console.log('⚡ FixNow Backend Connected:', data.database);
          return true;
        }
      }
    } catch (e) {
      isBackendOnline = false;
    }
    return false;
  }

  // Periodic or initial health check
  checkBackendHealth();

  window.FixNowAPI = {
    isOnline: function () {
      return isBackendOnline;
    },

    checkHealth: checkBackendHealth,

    /**
     * Customer Registration -> MongoDB db.users
     */
    registerCustomer: async function (userData) {
      if (await checkBackendHealth()) {
        try {
          const res = await fetch(`${API_BASE}/auth/customer/register`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              full_name: userData.fullName,
              mobile: userData.mobile,
              email: userData.email,
              password: userData.password,
              location: userData.location || userData.address || '',
              latitude: userData.latitude ? parseFloat(userData.latitude) : null,
              longitude: userData.longitude ? parseFloat(userData.longitude) : null
            })
          });
          const data = await res.json();
          if (res.ok && data.success) {
            return { success: true, user: data.user, deviceToken: data.deviceToken };
          } else {
            return { success: false, message: data.detail || 'Registration failed' };
          }
        } catch (e) {
          console.warn('Backend sync failed, falling back to local storage:', e);
        }
      }
      return null; // Signals fallback to local auth
    },

    /**
     * Provider Registration -> MongoDB db.users with GeoJSON Point & 2dsphere
     */
    registerProvider: async function (userData) {
      if (await checkBackendHealth()) {
        try {
          const res = await fetch(`${API_BASE}/auth/provider/register`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              full_name: userData.fullName,
              mobile: userData.mobile,
              email: userData.email,
              password: userData.password,
              service_category: userData.serviceCategory,
              service_title: userData.serviceTitle || '',
              experience_years: parseInt(userData.experienceYears, 10) || 5,
              address: userData.address || userData.serviceLocation || '',
              service_area: userData.serviceArea || '',
              city: userData.city || 'Local Area',
              pincode: userData.pincode || '',
              latitude: parseFloat(userData.latitude) || 17.4400,
              longitude: parseFloat(userData.longitude) || 78.4980,
              service_radius: parseInt(userData.serviceRadius, 10) || 10,
              short_description: userData.shortDescription || '',
              pricing: userData.pricing || []
            })
          });
          const data = await res.json();
          if (res.ok && data.success) {
            return { success: true, provider: data.provider, deviceToken: data.deviceToken };
          } else {
            return { success: false, message: data.detail || 'Registration failed' };
          }
        } catch (e) {
          console.warn('Backend sync failed, falling back to local storage:', e);
        }
      }
      return null;
    },

    /**
     * User Login -> MongoDB Authentication
     */
    login: async function (emailOrMobile, password, role) {
      if (await checkBackendHealth()) {
        try {
          const res = await fetch(`${API_BASE}/auth/login`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              email_or_mobile: emailOrMobile,
              password: password,
              role: role
            })
          });
          const data = await res.json();
          if (res.ok && data.success) {
            return { success: true, user: data.user, deviceToken: data.deviceToken, redirectUrl: data.redirectUrl };
          } else {
            return { success: false, message: data.detail || 'Login failed.' };
          }
        } catch (e) {
          console.warn('Backend sync failed, falling back to local auth:', e);
        }
      }
      return null;
    },

    /**
     * Send Real Email or SMS OTP (Forgot Password or Direct Email Login)
     */
    sendOtp: async function (identifier, channel, purpose, role) {
      if (await checkBackendHealth()) {
        try {
          const res = await fetch(`${API_BASE}/auth/otp/send`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              identifier: identifier,
              channel: channel || 'email',
              purpose: purpose || 'reset_password',
              role: role || null
            })
          });
          const data = await res.json();
          if (res.ok && data.success) {
            return { success: true, message: data.message, maskedTarget: data.maskedTarget };
          }
          return {
            success: false,
            status: res.status,
            message: data.detail || 'Could not send verification code.'
          };
        } catch (e) {
          return { success: false, message: 'Network error while reaching verification server.' };
        }
      }
      return {
        success: false,
        offline: true,
        message: 'Backend server is not connected. Start the FastAPI backend with SMTP/SMS credentials configured to send real OTP codes.'
      };
    },

    /**
     * Verify 6-digit Email OTP for Direct Login
     */
    verifyOtpLogin: async function (email, otp, role) {
      if (await checkBackendHealth()) {
        try {
          const res = await fetch(`${API_BASE}/auth/otp/verify-login`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ email: email, otp: otp, role: role || null })
          });
          const data = await res.json();
          if (res.ok && data.success) {
            return { success: true, user: data.user, deviceToken: data.deviceToken, redirectUrl: data.redirectUrl };
          }
          return { success: false, message: data.detail || 'Invalid or expired verification code.' };
        } catch (e) {
          return { success: false, message: 'Network error verifying OTP.' };
        }
      }
      return { success: false, offline: true, message: 'Verification server offline.' };
    },

    /**
     * Verify OTP and Reset Password
     */
    resetPassword: async function (identifier, otp, newPassword, confirmPassword, role) {
      if (await checkBackendHealth()) {
        try {
          const res = await fetch(`${API_BASE}/auth/password/reset`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              identifier: identifier,
              otp: otp,
              new_password: newPassword,
              confirm_password: confirmPassword,
              role: role || null
            })
          });
          const data = await res.json();
          if (res.ok && data.success) {
            return { success: true, message: data.message };
          }
          return { success: false, message: data.detail || 'Password reset failed.' };
        } catch (e) {
          return { success: false, message: 'Network error resetting password.' };
        }
      }
      return { success: false, offline: true, message: 'Verification server offline.' };
    },

    /**
     * Direct Email Login after 1st Verified Login (Device Trust Token)
     */
    directEmailLogin: async function (email, deviceToken, role) {
      if (await checkBackendHealth()) {
        try {
          const res = await fetch(`${API_BASE}/auth/direct-email-login`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              email: email,
              device_token: deviceToken,
              role: role || null
            })
          });
          const data = await res.json();
          if (res.ok && data.success) {
            return { success: true, user: data.user, redirectUrl: data.redirectUrl };
          }
          return { success: false, message: data.detail || 'Direct email login requires verification.' };
        } catch (e) {
          console.warn('Direct email login backend check failed:', e);
        }
      }
      return null;
    },

    /**
     * Geospatial Provider Search -> MongoDB $geoWithin / $centerSphere
     */
    getNearbyProviders: async function (lat, lng, radiusKm, category) {
      if (await checkBackendHealth()) {
        try {
          const catParam = category ? `&category=${encodeURIComponent(category)}` : '';
          const res = await fetch(`${API_BASE}/providers/nearby?lat=${lat}&lng=${lng}&radius_km=${radiusKm || 25}${catParam}`);
          if (res.ok) {
            const data = await res.json();
            return data.providers;
          }
        } catch (e) {
          console.warn('Backend provider query failed, falling back to local:', e);
        }
      }
      return null;
    },

    /**
     * Create Booking -> MongoDB db.bookings
     */
    createBooking: async function (booking) {
      if (await checkBackendHealth()) {
        try {
          const res = await fetch(`${API_BASE}/bookings`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              customer_id: booking.customerId,
              customer_name: booking.customerName,
              customer_phone: booking.customerPhone,
              customer_address: booking.customerAddress,
              provider_id: String(booking.providerId),
              provider_name: booking.providerName,
              provider_phone: booking.providerPhone || '',
              service_category: booking.serviceCategory,
              sub_service: booking.subService,
              date: booking.date,
              time_slot: booking.timeSlot,
              problem_desc: booking.problemDesc
            })
          });
          if (res.ok) {
            const data = await res.json();
            return data.booking;
          }
        } catch (e) {
          console.warn('Backend booking sync failed:', e);
        }
      }
      return null;
    },

    /**
     * Update Booking Status -> MongoDB db.bookings
     */
    updateBookingStatus: async function (requestId, newStatus) {
      if (await checkBackendHealth()) {
        try {
          const res = await fetch(`${API_BASE}/bookings/${requestId}/status`, {
            method: 'PATCH',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ status: newStatus })
          });
          if (res.ok) {
            return await res.json();
          }
        } catch (e) {
          console.warn('Backend booking status update failed:', e);
        }
      }
      return null;
    },

    /**
     * Update Provider Rate Card -> MongoDB db.users
     */
    updateRateCard: async function (providerId, pricingArray) {
      if (await checkBackendHealth()) {
        try {
          const res = await fetch(`${API_BASE}/providers/${providerId}/rate-card`, {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ pricing: pricingArray })
          });
          if (res.ok) {
            return await res.json();
          }
        } catch (e) {
          console.warn('Backend rate card sync failed:', e);
        }
      }
      return null;
    },

    /**
     * Household Digital Twin: Add Appliance -> MongoDB db.household_appliances
     */
    addAppliance: async function (appliance) {
      if (await checkBackendHealth()) {
        try {
          const res = await fetch(`${API_BASE}/household/appliances`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              id: appliance.id,
              customer_id: appliance.customerId,
              name: appliance.name,
              type: appliance.type,
              brand_model: appliance.brandModel,
              installed_date: appliance.installedDate,
              last_service_date: appliance.lastServiceDate,
              usage_level: appliance.usageLevel,
              status: appliance.status,
              health_score: appliance.healthScore,
              ai_recommendation: appliance.aiRecommendation
            })
          });
          if (res.ok) {
            const data = await res.json();
            return data.appliance;
          }
        } catch (e) {
          console.warn('Backend digital twin sync failed:', e);
        }
      }
      return null;
    },

    /**
     * Household Digital Twin: Delete Appliance -> MongoDB db.household_appliances
     */
    deleteAppliance: async function (applianceId) {
      if (await checkBackendHealth()) {
        try {
          const res = await fetch(`${API_BASE}/household/appliances/${applianceId}`, {
            method: 'DELETE'
          });
          if (res.ok) {
            return await res.json();
          }
        } catch (e) {
          console.warn('Backend digital twin delete failed:', e);
        }
      }
      return null;
    }
  };
})();
