use asta_linux_client::{detect_display_server, wayland, x11, DisplayServer};

fn main() {
    let ds = detect_display_server();
    println!("ASTA Linux Client · DisplayServer={ds:?}");
    match ds {
        DisplayServer::X11 => println!("X11 status: {:?}", x11::capture_screen(false, true)),
        DisplayServer::Wayland => {
            println!("Wayland portal status: {:?}", wayland::request_screencast_portal(false, true))
        }
        DisplayServer::Unknown => println!("No X11 or Wayland display server detected."),
    }
}
