//! Linux desktop session detection, X11, Wayland XDG Desktop Portal, and AT-SPI interfaces.

use std::env;

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum DisplayServer {
    X11,
    Wayland,
    Unknown,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum LinuxClientError {
    PermissionDenied(String),
    PortalUnavailable(String),
    UnsupportedDisplayServer,
    EmergencyStopped,
}

pub fn detect_display_server() -> DisplayServer {
    if env::var("WAYLAND_DISPLAY").map(|v| !v.is_empty()).unwrap_or(false)
        || env::var("XDG_SESSION_TYPE").map(|v| v == "wayland").unwrap_or(false)
    {
        return DisplayServer::Wayland;
    }
    if env::var("DISPLAY").map(|v| !v.is_empty()).unwrap_or(false)
        || env::var("XDG_SESSION_TYPE").map(|v| v == "x11").unwrap_or(false)
    {
        return DisplayServer::X11;
    }
    DisplayServer::Unknown
}

pub mod x11 {
    use super::LinuxClientError;

    pub fn capture_screen(authorized: bool, display_available: bool) -> Result<String, LinuxClientError> {
        if !authorized {
            return Err(LinuxClientError::PermissionDenied("Screen capture unauthorized (SEC_007)".into()));
        }
        if !display_available {
            return Err(LinuxClientError::UnsupportedDisplayServer);
        }
        Ok("X11_CAPTURE_READY".into())
    }
}

pub mod wayland {
    use super::LinuxClientError;

    pub fn request_screencast_portal(
        authorized: bool,
        portal_available: bool,
    ) -> Result<String, LinuxClientError> {
        if !authorized {
            return Err(LinuxClientError::PermissionDenied("Wayland portal capture unauthorized".into()));
        }
        if !portal_available {
            return Err(LinuxClientError::PortalUnavailable(
                "org.freedesktop.portal.ScreenCast unavailable; failing closed.".into(),
            ));
        }
        Ok("WAYLAND_PORTAL_SESSION_READY".into())
    }
}

pub mod atspi {
    #[derive(Debug, Clone, PartialEq, Eq)]
    pub struct AtSpiNode {
        pub name: String,
        pub role: String,
        pub is_password_text: bool,
    }

    impl AtSpiNode {
        pub fn new(name: &str, role: &str, is_password_text: bool) -> Self {
            Self {
                name: if is_password_text {
                    "[REDACTED_PASSWORD_FIELD]".to_string()
                } else {
                    name.to_string()
                },
                role: role.to_string(),
                is_password_text,
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn x11_fails_closed_when_unauthorized_or_missing_display() {
        assert_eq!(
            x11::capture_screen(false, true),
            Err(LinuxClientError::PermissionDenied("Screen capture unauthorized (SEC_007)".into()))
        );
        assert_eq!(
            x11::capture_screen(true, false),
            Err(LinuxClientError::UnsupportedDisplayServer)
        );
    }

    #[test]
    fn wayland_portal_unavailable_fails_safely() {
        assert!(matches!(
            wayland::request_screencast_portal(true, false),
            Err(LinuxClientError::PortalUnavailable(_))
        ));
    }

    #[test]
    fn atspi_redacts_password_role() {
        let node = atspi::AtSpiNode::new("secret123", "password text", true);
        assert_eq!(node.name, "[REDACTED_PASSWORD_FIELD]");
    }
}
