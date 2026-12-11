package lake;

import java.io.IOException;
import java.util.ArrayList;
import java.util.List;

import org.apache.hadoop.conf.Configuration;
import org.apache.hadoop.fs.azurebfs.extensions.SASTokenProvider;

/**
 * Entrega ao ABFS o SAS temporário emitido pela plataforma (credential vending) para cada caminho.
 *
 * Configuração da sessão: fs.azure.lake.sas.tokens = "conta/contêiner/prefixo::token conta/contêiner/prefixo::token"
 * O prefixo mais longo que contém o caminho pedido vence. Sem token correspondente o acesso é negado
 * (o Spark recebe erro de autorização em vez de cair na identidade do servidor).
 */
public class LakeSasTokenProvider implements SASTokenProvider {
    public static final String KEY = "fs.azure.lake.sas.tokens";

    private static final class Entry {
        final String account;
        final String container;
        final String prefix;
        final String token;

        Entry(String account, String container, String prefix, String token) {
            this.account = account;
            this.container = container;
            this.prefix = prefix;
            this.token = token;
        }
    }

    private final List<Entry> entries = new ArrayList<>();

    @Override
    public void initialize(Configuration configuration, String accountName) throws IOException {
        entries.clear();
        String raw = configuration.get(KEY, "");
        for (String item : raw.trim().split("\\s+")) {
            if (item.isEmpty()) {
                continue;
            }
            int sep = item.indexOf("::");
            if (sep < 0) {
                continue;
            }
            String where = item.substring(0, sep);
            String token = item.substring(sep + 2);
            if (token.startsWith("?")) {
                token = token.substring(1);
            }
            String[] parts = where.split("/", 3);
            if (parts.length < 2) {
                continue;
            }
            String prefix = parts.length == 3 ? trim(parts[2]) : "";
            entries.add(new Entry(parts[0], parts[1], prefix, token));
        }
    }

    private static String trim(String p) {
        String out = p;
        while (out.startsWith("/")) {
            out = out.substring(1);
        }
        while (out.endsWith("/")) {
            out = out.substring(0, out.length() - 1);
        }
        return out;
    }

    static boolean covers(String prefix, String path) {
        if (prefix.isEmpty()) {
            return true;
        }
        return path.equals(prefix) || path.startsWith(prefix + "/");
    }

    @Override
    public String getSASToken(String account, String fileSystem, String path, String operation) throws IOException {
        String acct = account.contains(".") ? account.substring(0, account.indexOf('.')) : account;
        String p = trim(path == null ? "" : path);
        Entry best = null;
        for (Entry e : entries) {
            if (e.account.equalsIgnoreCase(acct) && e.container.equals(fileSystem) && covers(e.prefix, p)) {
                if (best == null || e.prefix.length() > best.prefix.length()) {
                    best = e;
                }
            }
        }
        if (best == null) {
            throw new IOException("sem credencial da plataforma para " + fileSystem + "/" + p
                    + " (consulte a tabela pelo lakehouse_nb para receber acesso temporário)");
        }
        return best.token;
    }
}
