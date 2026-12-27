using System.Numerics;
using TruckLib.Models;

var model = Model.Open(args[0]);
var look = model.Looks[0];
Console.WriteLine($"parts={model.Parts.Count} looks={model.Looks.Count} mats={look.Materials.Count}");
foreach (var l in model.Looks) Console.WriteLine($"  look {l.Name}: {l.Materials.Count} mats [{string.Join(", ", l.Materials.Take(3).Select(Path.GetFileNameWithoutExtension))}]");
int pi = 0;
foreach (var part in model.Parts)
{
    foreach (var piece in part.Pieces)
    {
        var bmin = new Vector3(float.MaxValue); var bmax = new Vector3(float.MinValue);
        foreach (var v in piece.Vertices)
        {
            bmin = Vector3.Min(bmin, v.Position);
            bmax = Vector3.Max(bmax, v.Position);
        }
        var mat = piece.Material < look.Materials.Count ? look.Materials[(int)piece.Material] : "?";
        Console.WriteLine($"piece {pi} uvwidth={piece.TextureCoordinateWidth} uvsets={(piece.Vertices.Count>0?piece.Vertices[0].TextureCoordinates?.Count ?? 0:0)} mat={piece.Material} {Path.GetFileName(mat),-18} verts={piece.Vertices.Count,6} tris={piece.Triangles.Count,6} size={bmax.X-bmin.X:F2},{bmax.Y-bmin.Y:F2},{bmax.Z-bmin.Z:F2} min={bmin.X:F2},{bmin.Y:F2},{bmin.Z:F2}");
        pi++;
    }
}
