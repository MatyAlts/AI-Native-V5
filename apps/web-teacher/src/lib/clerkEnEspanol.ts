/**
 * HU-101: textos de Clerk en español (misma configuración que el web-student). Sin esto, el menú del usuario quedaba en
 * inglés («Open user menu», «Sign out») aunque el resto de la plataforma
 * hable en español.
 *
 * Base `esES` (la única de las variantes en español del paquete que trae los
 * textos de abrir y cerrar el menú del usuario). Las claves del menú se fijan
 * a mano para que no dependan de lo que traiga una versión futura del paquete.
 */
import { esES } from "@clerk/localizations"

export const localizacionClerk = {
  ...esES,
  userButton: {
    ...esES.userButton,
    action__addAccount: "Agregar cuenta",
    action__closeUserMenu: "Cerrar menú de usuario",
    action__manageAccount: "Administrar cuenta",
    action__openUserMenu: "Abrir menú de usuario",
    action__signOut: "Cerrar sesión",
    action__signOutAll: "Cerrar sesión en todas las cuentas",
  },
}
