using System.Buffers.Binary;
using System.Reflection.Metadata.Ecma335;
using System.Reflection.Metadata;
using System.Reflection.PortableExecutable;

byte[] image = File.ReadAllBytes(args[0]);
using var reader = new PEReader(new MemoryStream(image));
var metadata = reader.GetMetadataReader();
int metadataOffset = reader.PEHeaders.MetadataStartOffset;

// Keep event backing fields private so C# event subscriptions stay unambiguous.
var eventFields = new HashSet<int>();
foreach (TypeDefinitionHandle handle in metadata.TypeDefinitions)
{
    TypeDefinition type = metadata.GetTypeDefinition(handle);
    var eventNames = type.GetEvents().Select(e => metadata.GetEventDefinition(e).Name)
        .Select(metadata.GetString).ToHashSet(StringComparer.Ordinal);
    foreach (FieldDefinitionHandle field in type.GetFields())
        if (eventNames.Contains(metadata.GetString(metadata.GetFieldDefinition(field).Name)))
            eventFields.Add(MetadataTokens.GetRowNumber(field));
}

void Publicize(TableIndex table, int flagOffset, int publicFlag)
{
    int offset = metadataOffset + metadata.GetTableMetadataOffset(table) + flagOffset;
    int count = metadata.GetTableRowCount(table);
    int size = metadata.GetTableRowSize(table);
    for (int row = 0; row < count; row++, offset += size)
    {
        if (table == TableIndex.Field && eventFields.Contains(row + 1)) continue;
        var field = image.AsSpan(offset, 2);
        int flags = BinaryPrimitives.ReadUInt16LittleEndian(field);
        int visibility = table == TableIndex.TypeDef && (flags & 7) < 2 ? 1 : publicFlag;
        BinaryPrimitives.WriteUInt16LittleEndian(field, (ushort)((flags & ~7) | visibility));
    }
}

Publicize(TableIndex.TypeDef, 0, 2);
Publicize(TableIndex.Field, 0, 6);
Publicize(TableIndex.MethodDef, 6, 6);
File.WriteAllBytes(args[1], image);
