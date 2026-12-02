"""
Builds the full source file (user code + generated harness) for each language.

The harness reads test-case inputs as NDJSON (one JSON object per line) from
stdin, invokes the user's function for each test case, and emits all return
values at the end behind RESULT_MARKER so user stdout (debug prints) stays
separated from graded return values.
"""

RESULT_MARKER = "__CODINGPREP_RESULT__"
SUPPORTED_TYPES = {
    "int",
    "long",
    "double",
    "boolean",
    "string",
    "int[]",
    "long[]",
    "double[]",
    "string[]",
}


def build_python_source(user_code: str, function_name: str, parameter_names: list) -> str:
    return f"""
import sys, json

{user_code}

_outputs = []
for _line in sys.stdin:
    _line = _line.strip()
    if not _line:
        continue
    _input = json.loads(_line)
    _outputs.append({function_name}(**_input))

print("\\n{RESULT_MARKER}" + json.dumps(_outputs))
"""


def _java_arg_parser(name: str, ptype: str) -> str:
    var = f"arg_{name}"
    stream_expr = f'((java.util.List<?>) input.get("{name}")).stream()'
    parsers = {
        "int": f'int {var} = ((Number) input.get("{name}")).intValue();',
        "long": f'long {var} = ((Number) input.get("{name}")).longValue();',
        "double": f'double {var} = ((Number) input.get("{name}")).doubleValue();',
        "boolean": f'boolean {var} = (Boolean) input.get("{name}");',
        "string": f'String {var} = (String) input.get("{name}");',
        "int[]": f"int[] {var} = {stream_expr}.mapToInt(x -> ((Number) x).intValue()).toArray();",
        "long[]": f"long[] {var} = {stream_expr}.mapToLong(x -> ((Number) x).longValue()).toArray();",
        "double[]": f"double[] {var} = {stream_expr}.mapToDouble(x -> ((Number) x).doubleValue()).toArray();",
        "string[]": f"String[] {var} = {stream_expr}.map(x -> x == null ? null : String.valueOf(x)).toArray(String[]::new);",
    }
    if ptype not in parsers:
        raise ValueError(f"Unsupported Java parameter type: {ptype}")
    return parsers[ptype]


def _java_return_spec(return_type: str) -> tuple[str, str]:
    specs = {
        "int": ("int", "String formatted = String.valueOf(result);"),
        "long": ("long", "String formatted = String.valueOf(result);"),
        "double": ("double", "String formatted = String.valueOf(result);"),
        "boolean": ("boolean", "String formatted = String.valueOf(result);"),
        "string": ("String", "String formatted = formatJsonString(result);"),
        "int[]": ("int[]", "String formatted = formatIntArray(result);"),
        "long[]": ("long[]", "String formatted = formatLongArray(result);"),
        "double[]": ("double[]", "String formatted = formatDoubleArray(result);"),
        "string[]": ("String[]", "String formatted = formatStringArray(result);"),
    }
    if return_type not in specs:
        raise ValueError(f"Unsupported Java return type: {return_type}")
    return specs[return_type]


def build_java_source(
    user_code: str,
    function_name: str,
    parameter_names: list,
    parameter_types: list,
    return_type: str,
) -> str:
    """
    Expects user_code to define a public static method matching:
        public static <return_type> <function_name>(<typed params>) { ... }
    inside a class named `Solution`.
    """
    parse_lines = []
    call_args = []
    for name, ptype in zip(parameter_names, parameter_types):
        call_args.append(f"arg_{name}")
        parse_lines.append("            " + _java_arg_parser(name, ptype))

    java_return_type, format_stmt = _java_return_spec(return_type)

    return f'''
import java.util.*;
import java.io.*;

{user_code}

public class Main {{
    static List<String> splitTopLevel(String s, char sep) {{
        List<String> parts = new ArrayList<>();
        int depth = 0, start = 0;
        boolean inStr = false, esc = false;
        for (int i = 0; i < s.length(); i++) {{
            char c = s.charAt(i);
            if (esc) {{ esc = false; continue; }}
            if (c == '\\\\' && inStr) {{ esc = true; continue; }}
            if (c == '"') {{ inStr = !inStr; continue; }}
            if (!inStr) {{
                if (c == '[' || c == '{{') depth++;
                else if (c == ']' || c == '}}') depth--;
                else if (c == sep && depth == 0) {{
                    parts.add(s.substring(start, i));
                    start = i + 1;
                }}
            }}
        }}
        parts.add(s.substring(start));
        return parts;
    }}

    static int findTopLevelColon(String s) {{
        boolean inStr = false, esc = false;
        for (int i = 0; i < s.length(); i++) {{
            char c = s.charAt(i);
            if (esc) {{ esc = false; continue; }}
            if (c == '\\\\' && inStr) {{ esc = true; continue; }}
            if (c == '"') {{ inStr = !inStr; continue; }}
            if (!inStr && c == ':') return i;
        }}
        return -1;
    }}

    static String unescapeJsonString(String raw) {{
        String inner = raw.substring(1, raw.length() - 1);
        StringBuilder sb = new StringBuilder();
        for (int i = 0; i < inner.length(); i++) {{
            char c = inner.charAt(i);
            if (c == '\\\\' && i + 1 < inner.length()) {{
                char nxt = inner.charAt(++i);
                if (nxt == 'n') sb.append('\\n');
                else if (nxt == 'r') sb.append('\\r');
                else if (nxt == 't') sb.append('\\t');
                else sb.append(nxt);
            }} else {{
                sb.append(c);
            }}
        }}
        return sb.toString();
    }}

    static Object parseJsonScalar(String val) {{
        val = val.trim();
        if (val.equals("null")) return null;
        if (val.startsWith("\\"")) return unescapeJsonString(val);
        if (val.equals("true") || val.equals("false")) return Boolean.parseBoolean(val);
        if (val.indexOf('.') >= 0 || val.indexOf('e') >= 0 || val.indexOf('E') >= 0) {{
            return Double.parseDouble(val);
        }}
        return Long.parseLong(val);
    }}

    static Map<String, Object> parseFlatJson(String json) {{
        Map<String, Object> map = new LinkedHashMap<>();
        json = json.trim();
        String body = json.substring(1, json.length() - 1).trim();
        if (body.isEmpty()) return map;
        for (String part : splitTopLevel(body, ',')) {{
            int colon = findTopLevelColon(part);
            String key = unescapeJsonString(part.substring(0, colon).trim());
            String val = part.substring(colon + 1).trim();
            if (val.startsWith("[")) {{
                String inner = val.substring(1, val.length() - 1).trim();
                List<Object> list = new ArrayList<>();
                if (!inner.isEmpty()) {{
                    for (String item : splitTopLevel(inner, ',')) {{
                        list.add(parseJsonScalar(item));
                    }}
                }}
                map.put(key, list);
            }} else {{
                map.put(key, parseJsonScalar(val));
            }}
        }}
        return map;
    }}

    static String formatJsonString(String s) {{
        if (s == null) return "null";
        StringBuilder sb = new StringBuilder("\\"");
        for (int i = 0; i < s.length(); i++) {{
            char c = s.charAt(i);
            if (c == '\\\\') sb.append("\\\\\\\\");
            else if (c == '"') sb.append("\\\\\\"");
            else if (c == '\\n') sb.append("\\\\n");
            else if (c == '\\r') sb.append("\\\\r");
            else if (c == '\\t') sb.append("\\\\t");
            else sb.append(c);
        }}
        sb.append('"');
        return sb.toString();
    }}

    static String formatIntArray(int[] arr) {{
        if (arr == null) return "null";
        StringBuilder sb = new StringBuilder("[");
        for (int i = 0; i < arr.length; i++) {{
            if (i > 0) sb.append(",");
            sb.append(arr[i]);
        }}
        return sb.append("]").toString();
    }}

    static String formatLongArray(long[] arr) {{
        if (arr == null) return "null";
        StringBuilder sb = new StringBuilder("[");
        for (int i = 0; i < arr.length; i++) {{
            if (i > 0) sb.append(",");
            sb.append(arr[i]);
        }}
        return sb.append("]").toString();
    }}

    static String formatDoubleArray(double[] arr) {{
        if (arr == null) return "null";
        StringBuilder sb = new StringBuilder("[");
        for (int i = 0; i < arr.length; i++) {{
            if (i > 0) sb.append(",");
            sb.append(arr[i]);
        }}
        return sb.append("]").toString();
    }}

    static String formatStringArray(String[] arr) {{
        if (arr == null) return "null";
        StringBuilder sb = new StringBuilder("[");
        for (int i = 0; i < arr.length; i++) {{
            if (i > 0) sb.append(",");
            sb.append(formatJsonString(arr[i]));
        }}
        return sb.append("]").toString();
    }}

    public static void main(String[] args) throws Exception {{
        BufferedReader reader = new BufferedReader(new InputStreamReader(System.in));
        List<String> outputs = new ArrayList<>();
        String line;
        while ((line = reader.readLine()) != null) {{
            if (line.trim().isEmpty()) continue;
            Map<String, Object> input = parseFlatJson(line);
{chr(10).join(parse_lines)}
            {java_return_type} result = Solution.{function_name}({", ".join(call_args)});
            {format_stmt}
            outputs.add(formatted);
        }}
        System.out.println("\\n{RESULT_MARKER}[" + String.join(",", outputs) + "]");
    }}
}}
'''
