// gti-file-picker: el selector de ficheros de Racing Club+.
//
// No abre una ventana propia: usa GtkFileChooserNative, que dentro del
// sandbox de Flatpak va por org.freedesktop.portal.FileChooser. El portal
// muestra el selector fuera del sandbox y solo expone el fichero elegido
// (/run/user/.../doc/...), asi que la app no necesita --filesystem=home,
// xdg-documents ni xdg-download.
//
// Uso: gti-file-picker [--folder] [--title TEXTO]
// Imprime en stdout la ruta elegida y sale con 0. Cancelar: sale con 1.
// Sin sesion grafica (o sin portal): sale con 3.

#include <gtk/gtk.h>

#include <cstdio>
#include <cstring>

int main(int argc, char** argv) {
    bool folder = false;
    const char* title = "Racing Club+: elegi el paquete del juego";
    for (int i = 1; i < argc; ++i) {
        if (std::strcmp(argv[i], "--folder") == 0) folder = true;
        else if (std::strcmp(argv[i], "--title") == 0 && i + 1 < argc) title = argv[++i];
    }

    if (!gtk_init_check(&argc, &argv)) return 3;

    GtkFileChooserNative* dialog = gtk_file_chooser_native_new(
        title, nullptr,
        folder ? GTK_FILE_CHOOSER_ACTION_SELECT_FOLDER : GTK_FILE_CHOOSER_ACTION_OPEN,
        "_Abrir", "_Cancelar");

    if (!folder) {
        GtkFileFilter* game = gtk_file_filter_new();
        gtk_file_filter_set_name(game, "Paquete del juego (.zip, .7z, .rar)");
        gtk_file_filter_add_pattern(game, "*.zip");
        gtk_file_filter_add_pattern(game, "*.7z");
        gtk_file_filter_add_pattern(game, "*.rar");
        gtk_file_chooser_add_filter(GTK_FILE_CHOOSER(dialog), game);
        GtkFileFilter* all = gtk_file_filter_new();
        gtk_file_filter_set_name(all, "Todos los ficheros");
        gtk_file_filter_add_pattern(all, "*");
        gtk_file_chooser_add_filter(GTK_FILE_CHOOSER(dialog), all);
    }

    const int response = gtk_native_dialog_run(GTK_NATIVE_DIALOG(dialog));
    if (response == GTK_RESPONSE_ACCEPT) {
        char* path = gtk_file_chooser_get_filename(GTK_FILE_CHOOSER(dialog));
        if (path && *path) {
            std::printf("%s\n", path);
            std::fflush(stdout);
        }
        g_free(path);
    }
    g_object_unref(dialog);
    return response == GTK_RESPONSE_ACCEPT ? 0 : 1;
}
